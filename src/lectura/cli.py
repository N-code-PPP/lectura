"""Unified Typer CLI for Lectura (zero-Gemini-API lecture study compiler)."""

from __future__ import annotations

import pathlib
import sys
import time
from dataclasses import dataclass
from typing import Annotated, Literal

import typer
from rich.console import Console
from rich.table import Table

from lectura.cache import (
    AnkiOutboxStore,
    ApprovalsStore,
    FileLock,
    ManifestStore,
    SessionStore,
    write_if_changed,
)
from lectura.clipboard import ClipboardUnavailableError, read_clipboard, write_clipboard
from lectura.config import LecturaConfig, WorkspacePaths, load_config, resolve_workspace_paths
from lectura.doctor import run_doctor
from lectura.exporters.anki import export_anki_csvs, flush_anki_outbox, push_to_ankiconnect
from lectura.exporters.core import ExportDataset, build_export_dataset
from lectura.exporters.markdown import (
    build_topic_cluster_markdown,
    export_html_dashboard,
    export_notebooklm,
    export_obsidian,
)
from lectura.exporters.remnote import export_remnote
from lectura.identity import validate_source_id, validate_topic_slug
from lectura.ingest import ingest_sources
from lectura.schemas import LectureStatus, ManifestEntry, SourceEngine
from lectura.studio_kit import build_synthesis_prompt, init_studio_kit
from lectura.sync import import_pack_text, import_transcript_text, sync_workspace
from lectura.validator import apply_approval, resolve_topic_bucket, sync_mobile_checklists

app = typer.Typer(
    name="lectura",
    help="Lectura — Zero-Gemini-API local-first lecture study compiler.",
    no_args_is_help=True,
)
console = Console()


@dataclass(slots=True)
class _CliState:
    config_path: pathlib.Path | None
    root: pathlib.Path


def _get_state(ctx: typer.Context) -> _CliState:
    obj = ctx.obj
    if isinstance(obj, _CliState):
        return obj
    return _CliState(config_path=None, root=pathlib.Path.cwd().resolve())


def _load_env(ctx: typer.Context) -> tuple[LecturaConfig, WorkspacePaths, _CliState]:
    st = _get_state(ctx)
    cfg = load_config(config_path=st.config_path, project_root=st.root)
    paths = resolve_workspace_paths(cfg, project_root=st.root)
    return cfg, paths, st


@app.callback()
def main_callback(
    ctx: typer.Context,
    config: Annotated[
        pathlib.Path | None,
        typer.Option("--config", "-c", help="Path to lectura.toml config file."),
    ] = None,
    root: Annotated[
        pathlib.Path | None,
        typer.Option("--root", help="Workspace root directory (defaults to CWD)."),
    ] = None,
) -> None:
    """Configure workspace root and optional config path across Lectura commands."""
    resolved_root = (root or pathlib.Path.cwd()).resolve()
    ctx.obj = _CliState(config_path=config, root=resolved_root)


@app.command("init-studio")
def init_studio_cmd(
    ctx: typer.Context,
    out: Annotated[
        pathlib.Path | None,
        typer.Option("--out", help="Output directory for studio kit artifacts."),
    ] = None,
) -> None:
    """Generate Task Mode skill zips, AI Studio templates, Schema 1.0 JSON, and Apps Script."""
    cfg, paths, _ = _load_env(ctx)
    target_dir = (out or (paths.out_dir / "studio_kit")).resolve()
    files = init_studio_kit(cfg, target_dir)
    console.print(f"[green]Generated {len(files)} Studio/Task artifacts in {target_dir}:[/green]")
    for p in files:
        console.print(f"  - {p.name}")


@app.command("doctor")
def doctor_cmd(
    ctx: typer.Context,
    ankiconnect: Annotated[
        bool,
        typer.Option("--ankiconnect/--no-ankiconnect", help="Probe AnkiConnect on loopback."),
    ] = True,
) -> None:
    """Run local preflight checks (config, Drive dirs, .gdoc, Obsidian, AnkiConnect, yt-dlp)."""
    cfg, paths, st = _load_env(ctx)
    report = run_doctor(cfg, paths, config_path=st.config_path, check_ankiconnect=ankiconnect)
    table = Table(title="Lectura Preflight Diagnostics")
    table.add_column("Check", style="bold")
    table.add_column("Status")
    table.add_column("Detail")
    for chk in report.checks:
        color = {"ok": "green", "warn": "yellow", "fail": "red"}[chk.status]
        table.add_row(chk.name, f"[{color}]{chk.status.upper()}[/{color}]", chk.detail)
    console.print(table)
    if report.has_failures:
        raise typer.Exit(code=1)


@app.command("ingest")
def ingest_cmd(
    ctx: typer.Context,
    urls: Annotated[
        list[str] | None,
        typer.Argument(help="YouTube or Google Drive lecture URLs."),
    ] = None,
    input_files: Annotated[
        list[pathlib.Path] | None,
        typer.Option("--input", "-i", help="Input .md, .txt, or queue.csv file(s)."),
    ] = None,
    stdin: Annotated[
        bool,
        typer.Option("--stdin", help="Read lecture URLs/notes from standard input."),
    ] = False,
    local_videos: Annotated[
        list[pathlib.Path] | None,
        typer.Option("--local-video", help="Local media file(s) to register."),
    ] = None,
    section_tag: Annotated[
        str,
        typer.Option("--section-tag", help="Topic tag applied to positional URLs/files."),
    ] = "",
    expand_playlists: Annotated[
        bool,
        typer.Option("--expand-playlists", help="Expand YouTube playlist URLs via yt-dlp."),
    ] = False,
    expand_watch_playlists: Annotated[
        bool,
        typer.Option(
            "--expand-watch-playlists",
            help="Also expand /watch?...&list=... URLs as full playlists.",
        ),
    ] = False,
) -> None:
    """Ingest YouTube, Google Drive video/audio, queue.csv, Markdown, or local media."""
    _, paths, _ = _load_env(ctx)
    stdin_text = sys.stdin.read() if stdin else ""
    res = ingest_sources(
        paths,
        input_files=input_files or [],
        positional=urls or [],
        stdin_text=stdin_text,
        local_files=local_videos or [],
        section_tag=section_tag,
        expand_playlists=expand_playlists,
        expand_watch_playlists=expand_watch_playlists,
    )
    console.print(
        f"[green]Ingested:[/green] added={res.added}, updated={res.updated}, skipped={res.skipped}"
    )
    for w in res.warnings:
        console.print(f"[yellow]Warning:[/yellow] {w}")


@app.command("next")
def next_cmd(
    ctx: typer.Context,
    source_id: Annotated[
        str,
        typer.Option("--source-id", help="Select a specific source_id instead of next pending."),
    ] = "",
    copy: Annotated[
        bool,
        typer.Option("--copy", help="Copy prompt input block to OS clipboard."),
    ] = False,
) -> None:
    """Show the next pending lecture and update active session state."""
    _, paths, _ = _load_env(ctx)
    manifest = ManifestStore(paths.state_dir).load()
    ordered = sorted(manifest.values(), key=lambda e: (e.playlist_index, e.source_id))

    selected: ManifestEntry | None = None
    if source_id.strip():
        sid = validate_source_id(source_id.strip())
        selected = manifest.get(sid)
        if selected is None:
            console.print(f"[red]Unknown source_id:[/red] {sid}")
            raise typer.Exit(code=1)
    else:
        for entry in ordered:
            if entry.status in {
                LectureStatus.PENDING,
                LectureStatus.TRANSCRIBED,
                LectureStatus.REPAIR_NEEDED,
            }:
                selected = entry
                break

    if selected is None:
        console.print("[green]All manifest lectures are validated or exported![/green]")
        return

    sstore = SessionStore(paths.state_dir)
    session = sstore.load()
    session.active_source_id = selected.source_id
    sstore.save(session)

    console.print(f"[bold]Next Lecture:[/bold] {selected.source_id} ({selected.source_kind})")
    if selected.canonical_url:
        console.print(f"  URL: {selected.canonical_url}")
    if selected.source_filename:
        console.print(f"  Filename: {selected.source_filename}")
    if selected.local_path:
        console.print(f"  Local File: {selected.local_path}")
    if selected.section_tag:
        console.print(f"  Topic Hint: {selected.section_tag}")
    if selected.duration_sec is not None:
        mins = selected.duration_sec // 60
        console.print(f"  Duration: {mins} min ({selected.duration_sec}s)")
        if selected.source_kind == "google_drive_video" and selected.duration_sec > 3480:
            console.print(
                "[yellow]Routing hint:[/yellow] Drive video > 58 min; "
                "open in Google AI Studio (Neon/Hydrogen) instead of Task Mode."
            )

    stub = (
        f"source_id: {selected.source_id}\n"
        f"source_kind: {selected.source_kind}\n"
        f"source_filename: {selected.source_filename}\n"
        f"url: {selected.canonical_url}\n"
    )
    if copy:
        try:
            write_clipboard(stub)
            console.print("[cyan]Copied lecture metadata stub to clipboard.[/cyan]")
        except ClipboardUnavailableError as exc:
            console.print(f"[yellow]Clipboard skipped:[/yellow] {exc}")


@app.command("grab")
def grab_cmd(
    ctx: typer.Context,
    source_id: Annotated[
        str,
        typer.Option("--source-id", help="Expected source_id (defaults to active session)."),
    ] = "",
    file: Annotated[
        pathlib.Path | None,
        typer.Option("--file", "-f", help="Read JSON/transcript payload from file."),
    ] = None,
    stdin: Annotated[
        bool,
        typer.Option("--stdin", help="Read JSON/transcript payload from stdin."),
    ] = False,
    transcript: Annotated[
        bool,
        typer.Option("--transcript", help="Import as Hydrogen transcript Markdown."),
    ] = False,
    engine: Annotated[
        Literal["manual_json", "ai_studio", "gemini_task"],
        typer.Option("--engine", help="Extraction engine metadata tag."),
    ] = "manual_json",
    model: Annotated[
        str,
        typer.Option("--model", help="Extractor model identifier."),
    ] = "",
) -> None:
    """Import a study pack JSON or transcript from --file, --stdin, or clipboard."""
    cfg, paths, _ = _load_env(ctx)
    expected_sid = source_id.strip() or SessionStore(paths.state_dir).load().active_source_id

    if file is not None:
        raw_text = file.read_text(encoding="utf-8")
        origin = str(file)
    elif stdin:
        raw_text = sys.stdin.read()
        origin = "stdin"
    else:
        try:
            raw_text = read_clipboard()
            origin = "clipboard"
        except ClipboardUnavailableError as exc:
            console.print(f"[red]Clipboard error:[/red] {exc}")
            raise typer.Exit(code=1) from exc

    if transcript:
        if not expected_sid:
            console.print(
                "[red]--source-id or active `next` session required for --transcript.[/red]"
            )
            raise typer.Exit(code=1)
        out_path = import_transcript_text(paths, source_id=expected_sid, markdown_text=raw_text)
        console.print(f"[green]Saved transcript:[/green] {out_path}")
        return

    src_engine: SourceEngine = engine
    outcome = import_pack_text(
        cfg,
        paths,
        raw_text=raw_text,
        origin=origin,
        source_engine=src_engine,
        expected_source_id=expected_sid,
        model_name=model or cfg.studio.default_extractor_model,
    )
    if not outcome.success:
        console.print(f"[red]Import failed:[/red] {outcome.error}")
        if outcome.repair_prompt_path:
            console.print(f"[yellow]Repair prompt:[/yellow] {outcome.repair_prompt_path}")
        raise typer.Exit(code=1)
    console.print(f"[green]Validated {outcome.source_id}[/green] -> {outcome.cache_path}")
    for w in outcome.warnings:
        console.print(f"[yellow]Warning:[/yellow] {w}")


def _run_export_pipeline(
    cfg: LecturaConfig,
    paths: WorkspacePaths,
    *,
    targets: set[str],
    topic: str = "",
    ankiconnect: bool = False,
    anki_sync: bool = False,
    dry_run: bool = False,
) -> ExportDataset:
    sync_mobile_checklists(cfg, paths)
    dataset = build_export_dataset(cfg, paths, topic_filter=topic)
    prune_stale = not bool(topic.strip())

    if "anki" in targets:
        csv_res = export_anki_csvs(dataset, cfg, paths.out_dir / "anki")
        console.print(
            f"[green]Anki CSV:[/green] clean={csv_res.clean_count}, "
            f"quarantine={csv_res.quarantine_count}"
        )
        if ankiconnect:
            ac_res = push_to_ankiconnect(
                dataset,
                cfg,
                paths,
                topic_filter=topic,
                dry_run=dry_run,
                anki_sync=anki_sync,
            )
            if ac_res.queued_to_outbox:
                console.print(
                    f"[yellow]AnkiConnect offline ({ac_res.error}); "
                    "queued to state/anki_pending.json.[/yellow]"
                )
            else:
                console.print(
                    f"[green]AnkiConnect:[/green] added={ac_res.added}, "
                    f"updated={ac_res.updated}, unchanged={ac_res.unchanged}, "
                    f"synced={ac_res.synced}"
                )

    if "remnote" in targets:
        rem_res = export_remnote(dataset, cfg, paths.out_dir / "remnote", prune_stale=prune_stale)
        console.print(
            f"[green]RemNote:[/green] files={len(rem_res.files_written)}, "
            f"cards={rem_res.card_count}, quarantine={rem_res.quarantine_count}"
        )

    if "obsidian" in targets:
        obs_res = export_obsidian(dataset, cfg, paths, prune_stale=prune_stale)
        console.print(
            f"[green]Obsidian:[/green] notes={len(obs_res.files_written)}, "
            f"tx_mirrors={obs_res.mirrored_transcripts}, syn_mirrors={obs_res.mirrored_syntheses}"
        )

    if "notebooklm" in targets:
        nlm_res = export_notebooklm(dataset, cfg, paths, prune_stale=prune_stale)
        console.print(f"[green]NotebookLM:[/green] files={len(nlm_res.files_written)}")

    if not topic.strip() and not dry_run and dataset.lectures:
        mstore = ManifestStore(paths.state_dir)
        with FileLock(mstore.lock_path):
            manifest = mstore.load()
            exported_sids = {lec.entry.source_id for lec in dataset.lectures}
            changed = False
            for sid in exported_sids:
                entry = manifest.get(sid)
                if entry is not None and entry.status == LectureStatus.VALIDATED:
                    entry.status = LectureStatus.EXPORTED
                    changed = True
            if changed:
                mstore.save(manifest)

    return dataset


@app.command("sync")
def sync_cmd(
    ctx: typer.Context,
    immediate: Annotated[
        bool,
        typer.Option("--immediate", help="Bypass 2-poll inbox debounce window."),
    ] = False,
    export: Annotated[
        bool | None,
        typer.Option("--export/--no-export", help="Auto-export after importing packs/approvals."),
    ] = None,
    ankiconnect: Annotated[
        bool,
        typer.Option("--ankiconnect", help="Flush AnkiConnect outbox / push on export."),
    ] = False,
) -> None:
    """Sync queue.csv, Drive inbox/, extensionless AI Studio chats, transcripts, & checklists."""
    cfg, paths, _ = _load_env(ctx)
    rep = sync_workspace(cfg, paths, immediate=immediate)
    console.print(
        f"[green]Sync complete:[/green] packs={len(rep.imported_packs)}, "
        f"transcripts={len(rep.imported_transcripts)}, queue_added={rep.queue_rows_added}, "
        f"approvals_changed={rep.approvals_changed}"
    )
    for rp in rep.repair_prompts:
        console.print(f"[yellow]Repair prompt emitted:[/yellow] {rp}")
    for w in rep.warnings:
        console.print(f"[yellow]Warning:[/yellow] {w}")

    do_export = cfg.workspace.auto_export_on_sync if export is None else export
    if do_export and (rep.imported_packs or rep.approvals_changed):
        _run_export_pipeline(
            cfg,
            paths,
            targets={"anki", "remnote", "obsidian", "notebooklm"},
            ankiconnect=ankiconnect,
        )

    if ankiconnect or cfg.workspace.auto_sync_ankiconnect_on_watch:
        flushed = flush_anki_outbox(cfg, paths)
        if flushed is not None and not flushed.error:
            console.print(
                f"[green]Flushed AnkiConnect outbox:[/green] added={flushed.added}, "
                f"updated={flushed.updated}"
            )


@app.command("watch")
def watch_cmd(
    ctx: typer.Context,
    interval: Annotated[
        int | None,
        typer.Option("--interval", help="Polling interval in seconds."),
    ] = None,
    immediate: Annotated[
        bool,
        typer.Option("--immediate", help="Bypass 2-poll debounce on sync ticks."),
    ] = False,
    max_ticks: Annotated[
        int,
        typer.Option("--max-ticks", help="Stop after N polling ticks (0 = run until Ctrl-C)."),
    ] = 0,
    ankiconnect: Annotated[
        bool,
        typer.Option("--ankiconnect", help="Flush pending AnkiConnect outbox when online."),
    ] = False,
) -> None:
    """Poll Drive inbox, AI Studio chats, checklists, and AnkiConnect outbox under FileLock."""
    cfg, paths, _ = _load_env(ctx)
    poll_sec = interval if interval is not None else cfg.workspace.watch_interval_sec
    last_digest = ApprovalsStore(paths.state_dir).digest()
    ticks = 0

    try:
        while True:
            rep = sync_workspace(cfg, paths, immediate=immediate)
            cur_digest = ApprovalsStore(paths.state_dir).digest()
            delta = bool(rep.imported_packs or rep.approvals_changed or cur_digest != last_digest)
            last_digest = cur_digest

            should_push_anki = ankiconnect or cfg.workspace.auto_sync_ankiconnect_on_watch
            if delta and cfg.workspace.auto_export_on_sync:
                _run_export_pipeline(
                    cfg,
                    paths,
                    targets={"anki", "remnote", "obsidian", "notebooklm"},
                    ankiconnect=should_push_anki,
                )

            if should_push_anki and AnkiOutboxStore(paths.state_dir).load().pending:
                flushed = flush_anki_outbox(cfg, paths)
                if flushed is not None and not flushed.error:
                    console.print(
                        f"[green]Watch flushed Anki outbox:[/green] "
                        f"added={flushed.added}, updated={flushed.updated}"
                    )

            ticks += 1
            if max_ticks > 0 and ticks >= max_ticks:
                break
            time.sleep(max(poll_sec, 1))
    except KeyboardInterrupt:
        console.print("[yellow]Watch stopped.[/yellow]")


@app.command("approve")
def approve_cmd(
    ctx: typer.Context,
    guid: Annotated[str, typer.Argument(help="Item GUID to approve or reject.")],
    approve: Annotated[
        bool,
        typer.Option("--approve/--reject", help="Approve or permanently reject item GUID."),
    ] = True,
    override_text: Annotated[
        str,
        typer.Option("--override-text", help="Corrected text/answer/steps override."),
    ] = "",
    override_extra: Annotated[
        str,
        typer.Option("--override-extra", help="Optional corrected extra detail override."),
    ] = "",
) -> None:
    """Approve or reject a quarantined item with optional corrected text override."""
    cfg, paths, _ = _load_env(ctx)
    decision: Literal["approved", "rejected"] = "approved" if approve else "rejected"
    try:
        rec = apply_approval(
            cfg,
            paths,
            guid=guid,
            decision=decision,
            override_text=override_text,
            override_extra=override_extra,
        )
    except (KeyError, ValueError) as exc:
        console.print(f"[red]Approval error:[/red] {exc}")
        raise typer.Exit(code=1) from exc
    console.print(f"[green]{rec.decision.upper()}[/green] `{rec.guid}` ({rec.item_kind})")


@app.command("export")
def export_cmd(
    ctx: typer.Context,
    targets: Annotated[
        str,
        typer.Option("--targets", help="Comma-separated: anki,remnote,obsidian,notebooklm."),
    ] = "anki,remnote,obsidian,notebooklm",
    topic: Annotated[
        str,
        typer.Option("--topic", help="Comma-separated topic slugs/aliases filter."),
    ] = "",
    ankiconnect: Annotated[
        bool,
        typer.Option("--ankiconnect/--no-ankiconnect", help="Push clean cards via AnkiConnect."),
    ] = False,
    anki_sync: Annotated[
        bool,
        typer.Option("--anki-sync/--no-anki-sync", help="Trigger AnkiWeb sync after push."),
    ] = False,
    dry_run: Annotated[
        bool,
        typer.Option("--dry-run", help="Plan AnkiConnect push without writing Anki notes."),
    ] = False,
    anki_protocols: Annotated[
        bool | None,
        typer.Option("--anki-protocols/--no-anki-protocols", help="Override protocol Anki cards."),
    ] = None,
    anki_localizations: Annotated[
        bool | None,
        typer.Option(
            "--anki-localizations/--no-anki-localizations",
            help="Override localization Anki cards.",
        ),
    ] = None,
    remnote_ecd: Annotated[
        bool | None,
        typer.Option("--remnote-ecd/--no-remnote-ecd", help="Override #[[Extra Card Detail]]."),
    ] = None,
    per_lecture: Annotated[
        bool | None,
        typer.Option("--per-lecture/--no-per-lecture", help="Override RemNote per-lecture files."),
    ] = None,
    notebooklm_qa: Annotated[
        bool | None,
        typer.Option("--notebooklm-qa/--no-notebooklm-qa", help="Include vignettes in NotebookLM."),
    ] = None,
    notebooklm_transcripts: Annotated[
        bool | None,
        typer.Option(
            "--notebooklm-transcripts/--no-notebooklm-transcripts",
            help="Include raw transcripts in NotebookLM bundles.",
        ),
    ] = None,
) -> None:
    """Export validated study packs to Anki CSV/AnkiConnect, RemNote, Obsidian, & NotebookLM."""
    cfg, paths, _ = _load_env(ctx)
    eff = cfg.model_copy(deep=True)
    if anki_protocols is not None:
        eff.anki.include_protocol_cards = anki_protocols
    if anki_localizations is not None:
        eff.anki.include_localization_cards = anki_localizations
    if remnote_ecd is not None:
        eff.remnote.use_extra_card_detail = remnote_ecd
    if per_lecture is not None:
        eff.remnote.per_lecture_files = per_lecture
    if notebooklm_qa is not None:
        eff.notebooklm.include_qa = notebooklm_qa
    if notebooklm_transcripts is not None:
        eff.notebooklm.include_transcripts = notebooklm_transcripts

    valid_targets = {"anki", "remnote", "obsidian", "notebooklm"}
    chosen = {t.strip().lower() for t in targets.split(",") if t.strip()}
    unknown = chosen - valid_targets
    if not chosen or unknown:
        console.print(f"[red]Invalid --targets:[/red] {sorted(unknown)}")
        raise typer.Exit(code=1)

    dataset = _run_export_pipeline(
        eff,
        paths,
        targets=chosen,
        topic=topic,
        ankiconnect=ankiconnect,
        anki_sync=anki_sync,
        dry_run=dry_run,
    )
    console.print(
        f"[bold]Export done:[/bold] lectures={len(dataset.lectures)}, "
        f"conflicts={len(dataset.conflicts)}"
    )


@app.command("report")
def report_cmd(
    ctx: typer.Context,
    topic: Annotated[
        str,
        typer.Option("--topic", help="Optional comma-separated topic filter."),
    ] = "",
    out: Annotated[
        pathlib.Path | None,
        typer.Option("--out", help="Output dashboard HTML file path."),
    ] = None,
) -> None:
    """Generate self-contained offline coverage, quarantine, conflict, and yield HTML report."""
    cfg, paths, _ = _load_env(ctx)
    sync_mobile_checklists(cfg, paths)
    dataset = build_export_dataset(cfg, paths, topic_filter=topic)
    manifest = ManifestStore(paths.state_dir).load()
    target_html = (out or (paths.out_dir / "dashboard.html")).resolve()
    res = export_html_dashboard(dataset, manifest, target_html)
    console.print(
        f"[green]Dashboard written:[/green] {res.html_path} "
        f"(lectures={res.lecture_count}, conflicts={res.conflict_count}, "
        f"quarantine={res.quarantine_count})"
    )


@app.command("synth-prompt")
def synth_prompt_cmd(
    ctx: typer.Context,
    topic: Annotated[str, typer.Option("--topic", help="Topic bucket slug or alias.")],
    out: Annotated[
        pathlib.Path | None,
        typer.Option("--out", help="Optional path to save synthesis prompt."),
    ] = None,
    copy: Annotated[
        bool,
        typer.Option("--copy", help="Copy generated synthesis prompt to clipboard."),
    ] = False,
) -> None:
    """Build verified multi-lecture topic synthesis prompt for Google AI Studio Neon."""
    cfg, paths, _ = _load_env(ctx)
    resolved_topic, _ = resolve_topic_bucket(topic, "", cfg)
    dataset = build_export_dataset(cfg, paths, topic_filter=resolved_topic)
    cluster_md = build_topic_cluster_markdown(dataset, resolved_topic)
    prompt_text = build_synthesis_prompt(topic_bucket=resolved_topic, cluster_markdown=cluster_md)

    if out is not None:
        write_if_changed(out.resolve(), prompt_text)
    if copy:
        try:
            write_clipboard(prompt_text)
        except ClipboardUnavailableError as exc:
            console.print(f"[yellow]Clipboard skipped:[/yellow] {exc}")
    typer.echo(prompt_text)


@app.command("grab-synth")
def grab_synth_cmd(
    ctx: typer.Context,
    topic: Annotated[str, typer.Option("--topic", help="Topic bucket slug or alias.")],
    file: Annotated[
        pathlib.Path | None,
        typer.Option("--file", "-f", help="Read synthesis Markdown from file."),
    ] = None,
    stdin: Annotated[
        bool,
        typer.Option("--stdin", help="Read synthesis Markdown from stdin."),
    ] = False,
) -> None:
    """Save a Neon master topic synthesis Markdown and mirror into Obsidian if configured."""
    cfg, paths, _ = _load_env(ctx)
    resolved_topic, _ = resolve_topic_bucket(topic, "", cfg)
    validate_topic_slug(resolved_topic)

    if file is not None:
        raw_md = file.read_text(encoding="utf-8")
    elif stdin:
        raw_md = sys.stdin.read()
    else:
        try:
            raw_md = read_clipboard()
        except ClipboardUnavailableError as exc:
            console.print(f"[red]Clipboard error:[/red] {exc}")
            raise typer.Exit(code=1) from exc

    target = paths.out_dir / "syntheses" / f"{resolved_topic}_master.md"
    content = raw_md.rstrip() + "\n"
    write_if_changed(target, content)
    console.print(f"[green]Saved master synthesis:[/green] {target}")

    if paths.obsidian_vault_dir is not None:
        mirror = paths.obsidian_vault_dir / "_synthesis" / f"{resolved_topic}_master.md"
        write_if_changed(mirror, content)
        console.print(f"[green]Mirrored into Obsidian:[/green] {mirror}")


@app.command("status")
def status_cmd(ctx: typer.Context) -> None:
    """Show manifest pipeline status, quarantine queue, conflicts, and outbox summary."""
    cfg, paths, _ = _load_env(ctx)
    manifest = ManifestStore(paths.state_dir).load()
    outbox = AnkiOutboxStore(paths.state_dir).load()

    table = Table(title="Lectura Workspace Status")
    table.add_column("Index", justify="right")
    table.add_column("Source ID")
    table.add_column("Kind")
    table.add_column("Status")
    table.add_column("Topic")
    table.add_column("Visual Review")

    counts: dict[str, int] = {}
    for entry in sorted(manifest.values(), key=lambda e: (e.playlist_index, e.source_id)):
        counts[entry.status] = counts.get(entry.status, 0) + 1
        vr = "YES" if entry.needs_visual_review else "-"
        table.add_row(
            str(entry.playlist_index),
            entry.source_id,
            entry.source_kind,
            entry.status,
            entry.section_tag or "-",
            vr,
        )

    console.print(table)
    dataset = build_export_dataset(cfg, paths)
    q_total = sum(lec.pending_quarantine_count for lec in dataset.lectures)
    summary = ", ".join(f"{k}={v}" for k, v in sorted(counts.items())) or "empty"
    console.print(
        f"Manifest: {summary} | Quarantined items: {q_total} | "
        f"Conflicts: {len(dataset.conflicts)} | Anki outbox pending: {outbox.pending}"
    )

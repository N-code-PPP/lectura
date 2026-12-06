package com.lectura.test;

import com.lectura.core.AnkiExporter;
import com.lectura.core.ExportCore;
import com.lectura.core.Identity;
import com.lectura.core.MarkdownExporter;
import com.lectura.core.MiniJson;
import com.lectura.core.Models;
import com.lectura.core.RemNoteExporter;
import com.lectura.core.Validator;
import com.lectura.core.WorkspaceEngine;

import java.io.File;
import java.nio.file.Files;
import java.util.ArrayList;
import java.util.Arrays;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;

/** JVM core test suite & Python cross-language parity dump runner. */
public final class CoreParityTests {
    private static void assertTrue(boolean cond, String msg) {
        if (!cond) {
            throw new AssertionError("Assertion failed: " + msg);
        }
    }

    private static void assertEq(Object expected, Object actual, String msg) {
        if (expected == null ? actual != null : !expected.equals(actual)) {
            throw new AssertionError(msg + " -> expected=" + expected + ", actual=" + actual);
        }
    }

    private static void runUnitTests() throws Exception {
        // 1. MiniJson unicode & round-trip
        Map<String, Object> jm = new LinkedHashMap<>();
        jm.put("dose", "50 \u03bcg \u2264 20 \u2192 IV");
        jm.put("ok", Boolean.TRUE);
        jm.put("n", Integer.valueOf(42));
        String js = MiniJson.stringify(jm, true);
        Map<String, Object> back = MiniJson.parseObject(js);
        assertEq("50 \u03bcg \u2264 20 \u2192 IV", back.get("dose"), "MiniJson unicode roundtrip");
        assertEq(Boolean.TRUE, back.get("ok"), "MiniJson bool roundtrip");

        // 2. Identity URLs + Cloze AST + SHA-256 GUIDs
        assertEq("dQw4w9WgXcQ", Identity.extractYoutubeId("https://youtu.be/dQw4w9WgXcQ?t=12"), "youtu.be");
        assertEq("AbCdEf_1234", Identity.extractYoutubeId("https://www.youtube.com/live/AbCdEf_1234?si=abc"), "yt live");
        assertEq("1AbC_dEfGhI123", Identity.extractDriveFileId("https://drive.google.com/file/u/1/d/1AbC_dEfGhI123/view"), "drive u/1");
        assertEq("1:1000 epinephrine", ((Identity.ClozeSpan) Identity.parseClozeAst("Give {{1::1:1000 epinephrine::hint}}", true).get(1)).answer, "single colon safe");

        boolean caughtBroken = false;
        try {
            Identity.parseClozeAst("{{0::bad}}", true);
        } catch (Identity.ClozeParseException ex) {
            caughtBroken = true;
        }
        assertTrue(caughtBroken, "Cloze index 0 rejected");

        String anc1 = Identity.canonicalClozeAnchor("Dose is {{1::alteplase::h1}} IV.");
        String anc2 = Identity.canonicalClozeAnchor("Dose is {{c3::Alteplase}} IV.");
        assertEq(anc1, anc2, "Canonical cloze anchor parity");

        // 3. RemNote single-pass idempotency
        RemNoteExporter.ClozeRender rc = RemNoteExporter.formatRemnoteCloze("Give {{1::1:1000 epinephrine::CPP == MAP - ICP}} now.");
        assertEq("Give {{1:1000 epinephrine}}{({CPP = MAP - ICP})} now.", rc.rendered, "RemNote cloze render");
        RemNoteExporter.ClozeRender nh = RemNoteExporter.formatRemnoteCloze("Give {{c1::alteplase}} < 4.5h.");
        assertEq("Give {{alteplase}} < 4.5h.", nh.rendered, "RemNote empty hint omission");

        String[] adv = new String[]{
                ";;>1. ;<<1. ;;<1. ;>>1. :<<1. :>>1. ::>1. ::<1.",
                ">>A) <<A) <>A) >-A) ::A) :A> :>A) :<A) :-A) ;>A) ;<A) ;;A) ;-A)",
                "{{stray}} {({foo})} ::::>>>>===;;>1.>>A)::==>-",
                "Line 1\nLine 2\r\nLine 3"
        };
        for (String raw : adv) {
            String once = RemNoteExporter.sanitizeRemnoteText(raw);
            String twice = RemNoteExporter.sanitizeRemnoteText(once);
            assertEq(once, twice, "RemNote idempotency: " + raw);
            assertTrue(!RemNoteExporter.containsRemnoteDelimiter(once), "No leftover delimiters in: " + once);
            assertTrue(!once.contains("\n") && !once.contains("\r"), "No newlines in: " + once);
        }

        // 4. WorkspaceEngine full cycle
        File tmpRoot = Files.createTempDirectory("lectura_java_test").toFile();
        try {
            WorkspaceEngine eng = new WorkspaceEngine(tmpRoot);
            Map<String, Object> ingRes = eng.ingestText("https://www.youtube.com/watch?v=JavaTest001", "stroke");
            assertEq(1, ((List<?>) ingRes.get("added")).size(), "Ingest added 1");

            String stub = eng.buildNextPromptStub("");
            assertTrue(stub.contains("yt_JavaTest001"), "Next prompt stub contains sourceId");

            String packJson = "{"
                    + "\"schema_version\":\"1.0\","
                    + "\"source_kind\":\"youtube_url\","
                    + "\"source_id\":\"yt_JavaTest001\","
                    + "\"source_filename\":\"\","
                    + "\"title\":\"Stroke Java Core Test\","
                    + "\"speaker\":\"Dr. Park\","
                    + "\"topic_bucket\":\"stroke_vascular\","
                    + "\"executive_summary\":\"Clean summary.\","
                    + "\"needs_visual_review\":false,"
                    + "\"visual_review_reason\":\"\","
                    + "\"outline\":[{\"timestamp\":\"01:00\",\"heading\":\"H1\",\"key_points\":[]}],"
                    + "\"clinical_rules_cutoffs_and_trials\":[\"Dose 0.25 mg/kg\"],"
                    + "\"localization_chains\":[],"
                    + "\"ordered_protocols\":[{\"title\":\"Stroke Code\",\"trigger_context\":\"Acute deficit\",\"steps\":[\"Glucose\",\"CT head\"],\"evidence_quote\":\"Check glucose and CT\",\"timestamp\":\"02:00\",\"tags\":[\"stroke\"],\"confidence\":\"high\"}],"
                    + "\"comparison_table\":[],"
                    + "\"visual_anchors\":[],"
                    + "\"clinical_pearls_and_pitfalls\":[\"Rule out bleed first\"],"
                    + "\"cloze_items\":[{\"cloze_text\":\"Dose is {{1::tenecteplase 0.25 mg/kg}}.\",\"extra_detail\":\"Max 25 mg\",\"evidence_quote\":\"Tenecteplase 0.25 mg/kg bolus\",\"source_modality\":\"narration\",\"timestamp\":\"03:00\",\"linked_visual_timestamp\":\"\",\"tags\":[\"lectura_guid::spoof\",\"needs_review\",\"stroke\"],\"confidence\":\"needs_verify\"}],"
                    + "\"vignette_qas\":[]"
                    + "}";
            assertEq(Integer.valueOf(0), Integer.valueOf(eng.countValidatedForTopic("stroke")), "0 validated before import");
            Map<String, Object> badRes = eng.importPack("{broken json", "yt_JavaTest001", "ai_studio");
            assertEq(Boolean.FALSE, badRes.get("success"), "Invalid JSON rejected");
            String savedRp = eng.readRepairPrompt("yt_JavaTest001");
            assertTrue(!savedRp.isEmpty() && savedRp.contains("yt_JavaTest001"), "readRepairPrompt returns saved prompt");

            Map<String, Object> impRes = eng.importPack(packJson, "yt_JavaTest001", "ai_studio");
            assertEq(Boolean.TRUE, impRes.get("success"), "Import pack success");
            assertEq(1, impRes.get("quarantineCount"), "Quarantine count");
            assertEq(Integer.valueOf(1), Integer.valueOf(eng.countValidatedForTopic("stroke")), "1 validated after import");

            String snapStr = eng.getStateSnapshotJson();
            Map<String, Object> snap = MiniJson.parseObject(snapStr);
            List<?> qItems = MiniJson.asList(snap.get("quarantineItems"));
            assertEq(1, qItems.size(), "1 quarantine item in snapshot");
            Map<String, Object> kpis = MiniJson.asMap(snap.get("kpis"));
            assertTrue(kpis != null && kpis.containsKey("visualReviewLectures"), "kpis contains visualReviewLectures");
            List<?> vrEmpty = MiniJson.asList(snap.get("visualReviewQueue"));
            assertTrue(vrEmpty != null && vrEmpty.isEmpty(), "visualReviewQueue initially empty");

            String guid = MiniJson.asString(MiniJson.asMap(qItems.get(0)).get("guid"), "");
            eng.applyApproval(guid, "approved", "", "");

            Models.ExportOptions opts = new Models.ExportOptions();
            Map<String, Object> expRes = eng.exportAll(opts);
            assertEq(Integer.valueOf(2), expRes.get("ankiClean"), "1 approved cloze + 1 protocol = 2 clean cards");

            String vrPackJson = packJson
                    .replace("yt_JavaTest001", "yt_JavaTest002")
                    .replace("\"needs_visual_review\":false", "\"needs_visual_review\":true")
                    .replace("\"visual_review_reason\":\"\"", "\"visual_review_reason\":\"Blurry MRI at 03:00\"");
            Map<String, Object> vrImp = eng.importPack(vrPackJson, "", "ai_studio");
            assertEq(Boolean.TRUE, vrImp.get("success"), "Visual review pack imported");
            Map<String, Object> snap2 = MiniJson.parseObject(eng.getStateSnapshotJson());
            Map<String, Object> kpis2 = MiniJson.asMap(snap2.get("kpis"));
            assertEq(Long.valueOf(1L), Long.valueOf(((Number) kpis2.get("visualReviewLectures")).longValue()), "visualReviewLectures == 1");
            List<?> vrList = MiniJson.asList(snap2.get("visualReviewQueue"));
            assertEq(1, vrList.size(), "visualReviewQueue size == 1");
            assertEq("yt_JavaTest002", MiniJson.asString(MiniJson.asMap(vrList.get(0)).get("sourceId"), ""), "visualReviewQueue sourceId");

            // 5. Audio & timestamp window prompt builder + Drive audio kind toggle
            assertEq("01:04:30", Identity.formatTimestampHms(3870), "formatTimestampHms >= 1h");
            assertEq("04:30", Identity.formatTimestampHms(270), "formatTimestampHms < 1h");
            assertEq("00:04:30", Identity.formatTimestampFullHms(270), "formatTimestampFullHms");

            Map<String, Object> pmRes = eng.buildCustomPrompt(
                    "yt_JavaTest001", "audio_pdf", "01:00:00", "02:00:00", true,
                    "Stroke_Slides.pdf (p. 20-50)", "Focus on thrombolysis contraindications");
            String pmText = MiniJson.asString(pmRes.get("prompt"), "");
            assertTrue(pmText.contains("source_id: yt_JavaTest001"), "Custom prompt has source_id");
            assertTrue(pmText.contains("ANALYSIS WINDOW: 01:00:00 to 02:00:00 (~60 min)"), "Custom prompt has window");
            assertTrue(pmText.contains("TRIMMED AUDIO OFFSET"), "Custom prompt has trimmed offset guidance");
            assertTrue(pmText.contains("Stroke_Slides.pdf (p. 20-50)"), "Custom prompt includes PDF hint");
            assertTrue(pmText.contains("Focus on thrombolysis contraindications"), "Custom prompt includes focus");
            assertEq("https://www.youtube.com/watch?v=JavaTest001&t=3600s", MiniJson.asString(pmRes.get("jumpUrl"), ""), "YouTube jumpUrl at 1h");
            assertEq(Integer.valueOf(60), pmRes.get("windowMinutes"), "windowMinutes == 60");

            boolean caughtBadRange = false;
            try {
                eng.buildCustomPrompt("yt_JavaTest001", "audio_only", "02:00:00", "01:00:00", false, "", "");
            } catch (IllegalArgumentException ex) {
                caughtBadRange = true;
            }
            assertTrue(caughtBadRange, "End <= Start rejected");

            // Drive audio ingest & toggle
            eng.ingestText("https://drive.google.com/file/d/1DriveAudioTest99/view", "epilepsy", "google_drive_audio");
            assertEq("google_drive_audio", eng.loadManifest().get("gdrive_1DriveAudioTest99").sourceKind, "Drive audio ingest kind");
            eng.setSourceKind("gdrive_1DriveAudioTest99", "google_drive_video");
            assertEq("google_drive_video", eng.loadManifest().get("gdrive_1DriveAudioTest99").sourceKind, "Drive kind toggled to video");

            // 6. Segment merge + timestamp offset shift + transcript append
            String seg2Json = packJson
                    .replace("Stroke Java Core Test", "Stroke Part 2")
                    .replace("Clean summary.", "Part 2 summary on thrombectomy.")
                    .replace("Dose is {{1::tenecteplase 0.25 mg/kg}}.", "Thrombectomy window extends up to {{1::24 hours}} in DAWN/DEFUSE-3.")
                    .replace("\"confidence\":\"needs_verify\"", "\"confidence\":\"high\"")
                    .replace("\"timestamp\":\"03:00\"", "\"timestamp\":\"04:30\"");
            Map<String, Object> mergeRes = eng.importPack(seg2Json, "yt_JavaTest001", "ai_studio", true, 3600);
            assertEq(Boolean.TRUE, mergeRes.get("success"), "Segment 2 merge success");
            assertEq(Boolean.TRUE, mergeRes.get("merged"), "Segment 2 reported merged");
            assertEq(Integer.valueOf(3600), mergeRes.get("shiftedBySec"), "Shifted by 3600s");
            assertEq(Integer.valueOf(2), mergeRes.get("totalClozes"), "Merged pack has both segment 1 & segment 2 clozes");

            Models.StudyPack mergedPack = eng.loadPack("yt_JavaTest001");
            assertEq(2, mergedPack.clozeItems.size(), "Cached merged pack has 2 clozes");
            assertEq("01:04:30", mergedPack.clozeItems.get(1).timestamp, "Segment 2 timestamp shifted +1h to 01:04:30");

            eng.importTranscript("yt_JavaTest001", "---\nsource_id: \"yt_JavaTest001\"\n---\n[00:01:00] Hour 1 text\n", false);
            eng.importTranscript("yt_JavaTest001", "---\nsource_id: \"yt_JavaTest001\"\n---\n[01:01:00] Hour 2 text\n", true);
            String fullTx = WorkspaceEngine.readUtf8(new File(eng.transcriptsDir, "yt_JavaTest001_transcript.md"));
            assertTrue(fullTx.contains("[00:01:00] Hour 1 text") && fullTx.contains("[01:01:00] Hour 2 text"), "Transcript appended both segments");
            assertEq(fullTx.indexOf("---"), fullTx.indexOf("---\nsource_id"), "Single YAML frontmatter preserved on append");
            assertTrue(fullTx.indexOf("source_id", fullTx.indexOf("source_id") + 1) < 0, "Duplicate frontmatter stripped on append");
        } finally {
            deleteRec(tmpRoot);
        }
    }

    private static void deleteRec(File f) {
        if (f.isDirectory()) {
            File[] kids = f.listFiles();
            if (kids != null) {
                for (File k : kids) deleteRec(k);
            }
        }
        f.delete();
    }

    private static void dumpParity(String[] args) throws Exception {
        Map<String, Models.ManifestEntry> manifest = new LinkedHashMap<>();
        Map<String, Models.StudyPack> packs = new LinkedHashMap<>();
        List<Object> guidReports = new ArrayList<>();

        for (int i = 1; i < args.length; i++) {
            String raw = WorkspaceEngine.readUtf8(new File(args[i]));
            Models.StudyPack rawPack = Models.StudyPack.fromMap(MiniJson.parseObject(raw));
            Validator.LintResult lr = Validator.lintStudyPack(rawPack, "", null);
            Models.StudyPack pack = lr.pack;

            Models.ManifestEntry me = new Models.ManifestEntry();
            me.sourceId = pack.sourceId;
            me.sourceKind = pack.sourceKind;
            me.sourceFilename = pack.sourceFilename;
            me.playlistIndex = i;
            me.status = "VALIDATED";
            if ("youtube_url".equals(pack.sourceKind) && pack.sourceId.startsWith("yt_")) {
                me.canonicalUrl = Identity.canonicalYoutubeUrl(pack.sourceId.substring(3), null);
            } else if (pack.sourceId.startsWith("gdrive_")) {
                me.driveFileId = pack.sourceId.substring(7);
                me.canonicalUrl = Identity.canonicalDriveUrl(me.driveFileId, null);
            }
            manifest.put(pack.sourceId, me);
            packs.put(pack.sourceId, pack);

            Identity.LectureGuidIndex idx = lr.guidIndex;
            Map<String, Object> gm = new LinkedHashMap<>();
            gm.put("source_id", pack.sourceId);
            gm.put("cloze", guidList(idx.cloze));
            gm.put("vignette", guidList(idx.vignette));
            gm.put("protocol", guidList(idx.protocol));
            gm.put("localization", guidList(idx.localization));
            gm.put("comparison", guidList(idx.comparison));
            guidReports.add(gm);
        }

        Models.ExportDataset ds = ExportCore.buildExportDataset(
                manifest, packs, new LinkedHashMap<>(), new LinkedHashMap<>(), new LinkedHashMap<>(), ""
        );
        Models.ExportOptions opts = new Models.ExportOptions();
        opts.includeLocalizationCards = true;
        AnkiExporter.AnkiExportResult ankiRes = AnkiExporter.exportAnkiCsvs(ds, opts);
        RemNoteExporter.RemNoteExportResult remRes = RemNoteExporter.exportRemnote(ds, opts);

        List<Object> confOut = new ArrayList<>();
        for (Models.ClinicalConflict c : ds.conflicts) {
            Map<String, Object> cm = new LinkedHashMap<>();
            cm.put("entity_key", c.entityKey);
            cm.put("topic_bucket", c.topicBucket);
            cm.put("unit_kind", c.unitKind);
            cm.put("distinct_values", c.distinctValues);
            confOut.add(cm);
        }

        Map<String, Object> out = new LinkedHashMap<>();
        out.put("guids", guidReports);
        out.put("anki", new LinkedHashMap<String, Object>(ankiRes.files));
        out.put("remnote", new LinkedHashMap<String, Object>(remRes.files));
        out.put("conflicts", confOut);
        System.out.println(MiniJson.stringify(out, false));
    }

    private static List<Object> guidList(List<Identity.ItemIdentity> ids) {
        List<Object> list = new ArrayList<>();
        for (Identity.ItemIdentity id : ids) list.add(id.guid);
        return list;
    }

    public static void main(String[] args) throws Exception {
        if (args.length >= 2 && "--dump-parity".equals(args[0])) {
            dumpParity(args);
            return;
        }
        runUnitTests();
        System.out.println("CoreParityTests: ALL PASSED");
    }
}

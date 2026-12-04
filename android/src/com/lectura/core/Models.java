package com.lectura.core;

import java.util.ArrayList;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;

/** Schema 1.0 study pack, manifest, approval, and export models (Java 8 compatible). */
public final class Models {
    private Models() {}

    public static final String SCHEMA_VERSION = "1.0";

    public static final class OutlineSection {
        public String timestamp = "";
        public String heading = "";
        public List<String> keyPoints = new ArrayList<>();

        public static OutlineSection fromMap(Map<String, Object> m) {
            OutlineSection s = new OutlineSection();
            s.timestamp = MiniJson.asString(m.get("timestamp"), "");
            s.heading = MiniJson.asString(m.get("heading"), "");
            List<Object> kps = MiniJson.asList(m.get("key_points"));
            if (kps != null) {
                for (Object o : kps) {
                    s.keyPoints.add(MiniJson.asString(o, ""));
                }
            }
            return s;
        }

        public Map<String, Object> toMap() {
            Map<String, Object> m = new LinkedHashMap<>();
            m.put("timestamp", timestamp);
            m.put("heading", heading);
            m.put("key_points", new ArrayList<Object>(keyPoints));
            return m;
        }
    }

    public static final class LocalizationChain {
        public String syndromeOrPresentation = "";
        public String affectedStructures = "";
        public String neuraxisLevel = "";
        public String vascularOrAnatomicCorrelate = "";
        public String keyRuleInOut = "";
        public String evidenceQuote = "";
        public String timestamp = "00:00";
        public List<String> tags = new ArrayList<>();
        public String confidence = "high";

        public LocalizationChain copy() {
            LocalizationChain c = new LocalizationChain();
            c.syndromeOrPresentation = syndromeOrPresentation;
            c.affectedStructures = affectedStructures;
            c.neuraxisLevel = neuraxisLevel;
            c.vascularOrAnatomicCorrelate = vascularOrAnatomicCorrelate;
            c.keyRuleInOut = keyRuleInOut;
            c.evidenceQuote = evidenceQuote;
            c.timestamp = timestamp;
            c.tags = new ArrayList<>(tags);
            c.confidence = confidence;
            return c;
        }

        public static LocalizationChain fromMap(Map<String, Object> m) {
            LocalizationChain c = new LocalizationChain();
            c.syndromeOrPresentation = MiniJson.asString(m.get("syndrome_or_presentation"), "");
            c.affectedStructures = MiniJson.asString(m.get("affected_structures"), "");
            c.neuraxisLevel = MiniJson.asString(m.get("neuraxis_level"), "");
            c.vascularOrAnatomicCorrelate = MiniJson.asString(m.get("vascular_or_anatomic_correlate"), "");
            c.keyRuleInOut = MiniJson.asString(m.get("key_rule_in_out"), "");
            c.evidenceQuote = MiniJson.asString(m.get("evidence_quote"), "");
            c.timestamp = MiniJson.asString(m.get("timestamp"), "00:00");
            c.confidence = MiniJson.asString(m.get("confidence"), "high");
            List<Object> t = MiniJson.asList(m.get("tags"));
            if (t != null) {
                for (Object o : t) {
                    c.tags.add(MiniJson.asString(o, ""));
                }
            }
            return c;
        }

        public Map<String, Object> toMap() {
            Map<String, Object> m = new LinkedHashMap<>();
            m.put("syndrome_or_presentation", syndromeOrPresentation);
            m.put("affected_structures", affectedStructures);
            m.put("neuraxis_level", neuraxisLevel);
            m.put("vascular_or_anatomic_correlate", vascularOrAnatomicCorrelate);
            m.put("key_rule_in_out", keyRuleInOut);
            m.put("evidence_quote", evidenceQuote);
            m.put("timestamp", timestamp);
            m.put("tags", new ArrayList<Object>(tags));
            m.put("confidence", confidence);
            return m;
        }
    }

    public static final class OrderedProtocol {
        public String title = "";
        public String triggerContext = "";
        public List<String> steps = new ArrayList<>();
        public String evidenceQuote = "";
        public String timestamp = "00:00";
        public List<String> tags = new ArrayList<>();
        public String confidence = "high";

        public OrderedProtocol copy() {
            OrderedProtocol p = new OrderedProtocol();
            p.title = title;
            p.triggerContext = triggerContext;
            p.steps = new ArrayList<>(steps);
            p.evidenceQuote = evidenceQuote;
            p.timestamp = timestamp;
            p.tags = new ArrayList<>(tags);
            p.confidence = confidence;
            return p;
        }

        public static OrderedProtocol fromMap(Map<String, Object> m) {
            OrderedProtocol p = new OrderedProtocol();
            p.title = MiniJson.asString(m.get("title"), "");
            p.triggerContext = MiniJson.asString(m.get("trigger_context"), "");
            List<Object> st = MiniJson.asList(m.get("steps"));
            if (st != null) {
                for (Object o : st) {
                    p.steps.add(MiniJson.asString(o, ""));
                }
            }
            p.evidenceQuote = MiniJson.asString(m.get("evidence_quote"), "");
            p.timestamp = MiniJson.asString(m.get("timestamp"), "00:00");
            p.confidence = MiniJson.asString(m.get("confidence"), "high");
            List<Object> t = MiniJson.asList(m.get("tags"));
            if (t != null) {
                for (Object o : t) {
                    p.tags.add(MiniJson.asString(o, ""));
                }
            }
            return p;
        }

        public Map<String, Object> toMap() {
            Map<String, Object> m = new LinkedHashMap<>();
            m.put("title", title);
            m.put("trigger_context", triggerContext);
            m.put("steps", new ArrayList<Object>(steps));
            m.put("evidence_quote", evidenceQuote);
            m.put("timestamp", timestamp);
            m.put("tags", new ArrayList<Object>(tags));
            m.put("confidence", confidence);
            return m;
        }
    }

    public static final class ComparisonRow {
        public String tableGroup = "";
        public String entity = "";
        public String localizationOrMechanism = "";
        public String hallmarkFeatures = "";
        public String workupAndImaging = "";
        public String managementAndPitfalls = "";
        public String evidenceQuote = "";
        public String sourceModality = "narration";
        public String timestamp = "00:00";
        public String confidence = "high";

        public ComparisonRow copy() {
            ComparisonRow r = new ComparisonRow();
            r.tableGroup = tableGroup;
            r.entity = entity;
            r.localizationOrMechanism = localizationOrMechanism;
            r.hallmarkFeatures = hallmarkFeatures;
            r.workupAndImaging = workupAndImaging;
            r.managementAndPitfalls = managementAndPitfalls;
            r.evidenceQuote = evidenceQuote;
            r.sourceModality = sourceModality;
            r.timestamp = timestamp;
            r.confidence = confidence;
            return r;
        }

        public static ComparisonRow fromMap(Map<String, Object> m) {
            ComparisonRow r = new ComparisonRow();
            r.tableGroup = MiniJson.asString(m.get("table_group"), "");
            r.entity = MiniJson.asString(m.get("entity"), "");
            r.localizationOrMechanism = MiniJson.asString(m.get("localization_or_mechanism"), "");
            r.hallmarkFeatures = MiniJson.asString(m.get("hallmark_features"), "");
            r.workupAndImaging = MiniJson.asString(m.get("workup_and_imaging"), "");
            r.managementAndPitfalls = MiniJson.asString(m.get("management_and_pitfalls"), "");
            r.evidenceQuote = MiniJson.asString(m.get("evidence_quote"), "");
            r.sourceModality = MiniJson.asString(m.get("source_modality"), "narration");
            r.timestamp = MiniJson.asString(m.get("timestamp"), "00:00");
            r.confidence = MiniJson.asString(m.get("confidence"), "high");
            return r;
        }

        public Map<String, Object> toMap() {
            Map<String, Object> m = new LinkedHashMap<>();
            m.put("table_group", tableGroup);
            m.put("entity", entity);
            m.put("localization_or_mechanism", localizationOrMechanism);
            m.put("hallmark_features", hallmarkFeatures);
            m.put("workup_and_imaging", workupAndImaging);
            m.put("management_and_pitfalls", managementAndPitfalls);
            m.put("evidence_quote", evidenceQuote);
            m.put("source_modality", sourceModality);
            m.put("timestamp", timestamp);
            m.put("confidence", confidence);
            return m;
        }
    }

    public static final class VisualAnchor {
        public String timestamp = "00:00";
        public String visualType = "slide_table";
        public String summary = "";
        public boolean needsHighresZoom = false;

        public static VisualAnchor fromMap(Map<String, Object> m) {
            VisualAnchor v = new VisualAnchor();
            v.timestamp = MiniJson.asString(m.get("timestamp"), "00:00");
            v.visualType = MiniJson.asString(m.get("visual_type"), "slide_table");
            v.summary = MiniJson.asString(m.get("summary"), "");
            v.needsHighresZoom = MiniJson.asBool(m.get("needs_highres_zoom"), false);
            return v;
        }

        public Map<String, Object> toMap() {
            Map<String, Object> m = new LinkedHashMap<>();
            m.put("timestamp", timestamp);
            m.put("visual_type", visualType);
            m.put("summary", summary);
            m.put("needs_highres_zoom", Boolean.valueOf(needsHighresZoom));
            return m;
        }
    }

    public static final class ClozeItem {
        public String clozeText = "";
        public String extraDetail = "";
        public String evidenceQuote = "";
        public String sourceModality = "narration";
        public String timestamp = "00:00";
        public String linkedVisualTimestamp = "";
        public List<String> tags = new ArrayList<>();
        public String confidence = "high";

        public ClozeItem copy() {
            ClozeItem c = new ClozeItem();
            c.clozeText = clozeText;
            c.extraDetail = extraDetail;
            c.evidenceQuote = evidenceQuote;
            c.sourceModality = sourceModality;
            c.timestamp = timestamp;
            c.linkedVisualTimestamp = linkedVisualTimestamp;
            c.tags = new ArrayList<>(tags);
            c.confidence = confidence;
            return c;
        }

        public static ClozeItem fromMap(Map<String, Object> m) {
            ClozeItem c = new ClozeItem();
            c.clozeText = MiniJson.asString(m.get("cloze_text"), "");
            c.extraDetail = MiniJson.asString(m.get("extra_detail"), "");
            c.evidenceQuote = MiniJson.asString(m.get("evidence_quote"), "");
            c.sourceModality = MiniJson.asString(m.get("source_modality"), "narration");
            c.timestamp = MiniJson.asString(m.get("timestamp"), "00:00");
            c.linkedVisualTimestamp = MiniJson.asString(m.get("linked_visual_timestamp"), "");
            c.confidence = MiniJson.asString(m.get("confidence"), "high");
            List<Object> t = MiniJson.asList(m.get("tags"));
            if (t != null) {
                for (Object o : t) {
                    c.tags.add(MiniJson.asString(o, ""));
                }
            }
            return c;
        }

        public Map<String, Object> toMap() {
            Map<String, Object> m = new LinkedHashMap<>();
            m.put("cloze_text", clozeText);
            m.put("extra_detail", extraDetail);
            m.put("evidence_quote", evidenceQuote);
            m.put("source_modality", sourceModality);
            m.put("timestamp", timestamp);
            m.put("linked_visual_timestamp", linkedVisualTimestamp);
            m.put("tags", new ArrayList<Object>(tags));
            m.put("confidence", confidence);
            return m;
        }
    }

    public static final class VignetteQA {
        public String stem = "";
        public String question = "";
        public String answer = "";
        public String localizationAndRationale = "";
        public String evidenceQuote = "";
        public String sourceModality = "narration";
        public String timestamp = "00:00";
        public String linkedVisualTimestamp = "";
        public List<String> tags = new ArrayList<>();
        public String confidence = "high";

        public VignetteQA copy() {
            VignetteQA v = new VignetteQA();
            v.stem = stem;
            v.question = question;
            v.answer = answer;
            v.localizationAndRationale = localizationAndRationale;
            v.evidenceQuote = evidenceQuote;
            v.sourceModality = sourceModality;
            v.timestamp = timestamp;
            v.linkedVisualTimestamp = linkedVisualTimestamp;
            v.tags = new ArrayList<>(tags);
            v.confidence = confidence;
            return v;
        }

        public static VignetteQA fromMap(Map<String, Object> m) {
            VignetteQA v = new VignetteQA();
            v.stem = MiniJson.asString(m.get("stem"), "");
            v.question = MiniJson.asString(m.get("question"), "");
            v.answer = MiniJson.asString(m.get("answer"), "");
            v.localizationAndRationale = MiniJson.asString(m.get("localization_and_rationale"), "");
            v.evidenceQuote = MiniJson.asString(m.get("evidence_quote"), "");
            v.sourceModality = MiniJson.asString(m.get("source_modality"), "narration");
            v.timestamp = MiniJson.asString(m.get("timestamp"), "00:00");
            v.linkedVisualTimestamp = MiniJson.asString(m.get("linked_visual_timestamp"), "");
            v.confidence = MiniJson.asString(m.get("confidence"), "high");
            List<Object> t = MiniJson.asList(m.get("tags"));
            if (t != null) {
                for (Object o : t) {
                    v.tags.add(MiniJson.asString(o, ""));
                }
            }
            return v;
        }

        public Map<String, Object> toMap() {
            Map<String, Object> m = new LinkedHashMap<>();
            m.put("stem", stem);
            m.put("question", question);
            m.put("answer", answer);
            m.put("localization_and_rationale", localizationAndRationale);
            m.put("evidence_quote", evidenceQuote);
            m.put("source_modality", sourceModality);
            m.put("timestamp", timestamp);
            m.put("linked_visual_timestamp", linkedVisualTimestamp);
            m.put("tags", new ArrayList<Object>(tags));
            m.put("confidence", confidence);
            return m;
        }
    }

    public static final class StudyPack {
        public String schemaVersion = SCHEMA_VERSION;
        public String sourceKind = "youtube_url";
        public String sourceId = "";
        public String sourceFilename = "";
        public String title = "";
        public String speaker = "";
        public String topicBucket = "general_neurology";
        public String executiveSummary = "";
        public boolean needsVisualReview = false;
        public String visualReviewReason = "";
        public List<OutlineSection> outline = new ArrayList<>();
        public List<String> clinicalRulesCutoffsAndTrials = new ArrayList<>();
        public List<LocalizationChain> localizationChains = new ArrayList<>();
        public List<OrderedProtocol> orderedProtocols = new ArrayList<>();
        public List<ComparisonRow> comparisonTable = new ArrayList<>();
        public List<VisualAnchor> visualAnchors = new ArrayList<>();
        public List<String> clinicalPearlsAndPitfalls = new ArrayList<>();
        public List<ClozeItem> clozeItems = new ArrayList<>();
        public List<VignetteQA> vignetteQas = new ArrayList<>();

        public StudyPack deepCopy() {
            StudyPack p = new StudyPack();
            p.schemaVersion = schemaVersion;
            p.sourceKind = sourceKind;
            p.sourceId = sourceId;
            p.sourceFilename = sourceFilename;
            p.title = title;
            p.speaker = speaker;
            p.topicBucket = topicBucket;
            p.executiveSummary = executiveSummary;
            p.needsVisualReview = needsVisualReview;
            p.visualReviewReason = visualReviewReason;
            for (OutlineSection s : outline) {
                OutlineSection sc = new OutlineSection();
                sc.timestamp = s.timestamp;
                sc.heading = s.heading;
                sc.keyPoints = new ArrayList<>(s.keyPoints);
                p.outline.add(sc);
            }
            p.clinicalRulesCutoffsAndTrials = new ArrayList<>(clinicalRulesCutoffsAndTrials);
            for (LocalizationChain l : localizationChains) {
                p.localizationChains.add(l.copy());
            }
            for (OrderedProtocol o : orderedProtocols) {
                p.orderedProtocols.add(o.copy());
            }
            for (ComparisonRow r : comparisonTable) {
                p.comparisonTable.add(r.copy());
            }
            for (VisualAnchor va : visualAnchors) {
                VisualAnchor vac = new VisualAnchor();
                vac.timestamp = va.timestamp;
                vac.visualType = va.visualType;
                vac.summary = va.summary;
                vac.needsHighresZoom = va.needsHighresZoom;
                p.visualAnchors.add(vac);
            }
            p.clinicalPearlsAndPitfalls = new ArrayList<>(clinicalPearlsAndPitfalls);
            for (ClozeItem c : clozeItems) {
                p.clozeItems.add(c.copy());
            }
            for (VignetteQA v : vignetteQas) {
                p.vignetteQas.add(v.copy());
            }
            return p;
        }

        public static StudyPack fromMap(Map<String, Object> m) {
            String sv = MiniJson.asStrictString(m.get("schema_version"));
            if (!SCHEMA_VERSION.equals(sv)) {
                throw new IllegalArgumentException("schema_version must be '1.0', got " + sv);
            }
            String sk = MiniJson.asStrictString(m.get("source_kind"));
            if (sk == null
                    || (!"youtube_url".equals(sk)
                            && !"google_drive_video".equals(sk)
                            && !"google_drive_audio".equals(sk)
                            && !"local_file".equals(sk))) {
                throw new IllegalArgumentException("Invalid source_kind: " + sk);
            }
            String sid = MiniJson.asStrictString(m.get("source_id"));
            Identity.validateSourceId(sid);

            StudyPack p = new StudyPack();
            p.schemaVersion = sv;
            p.sourceKind = sk;
            p.sourceId = sid;
            p.sourceFilename = MiniJson.asString(m.get("source_filename"), "");
            p.title = MiniJson.asString(m.get("title"), "");
            p.speaker = MiniJson.asString(m.get("speaker"), "");
            p.topicBucket = MiniJson.asString(m.get("topic_bucket"), "general_neurology");
            p.executiveSummary = MiniJson.asString(m.get("executive_summary"), "");
            p.needsVisualReview = MiniJson.asBool(m.get("needs_visual_review"), false);
            p.visualReviewReason = MiniJson.asString(m.get("visual_review_reason"), "");

            List<Object> out = MiniJson.asList(m.get("outline"));
            if (out != null) {
                for (Object o : out) {
                    Map<String, Object> om = MiniJson.asMap(o);
                    if (om != null) {
                        p.outline.add(OutlineSection.fromMap(om));
                    }
                }
            }
            List<Object> rules = MiniJson.asList(m.get("clinical_rules_cutoffs_and_trials"));
            if (rules != null) {
                for (Object o : rules) {
                    p.clinicalRulesCutoffsAndTrials.add(MiniJson.asString(o, ""));
                }
            }
            List<Object> locs = MiniJson.asList(m.get("localization_chains"));
            if (locs != null) {
                for (Object o : locs) {
                    Map<String, Object> lm = MiniJson.asMap(o);
                    if (lm != null) {
                        p.localizationChains.add(LocalizationChain.fromMap(lm));
                    }
                }
            }
            List<Object> protos = MiniJson.asList(m.get("ordered_protocols"));
            if (protos != null) {
                for (Object o : protos) {
                    Map<String, Object> pm = MiniJson.asMap(o);
                    if (pm != null) {
                        p.orderedProtocols.add(OrderedProtocol.fromMap(pm));
                    }
                }
            }
            List<Object> comps = MiniJson.asList(m.get("comparison_table"));
            if (comps != null) {
                for (Object o : comps) {
                    Map<String, Object> cm = MiniJson.asMap(o);
                    if (cm != null) {
                        p.comparisonTable.add(ComparisonRow.fromMap(cm));
                    }
                }
            }
            List<Object> visuals = MiniJson.asList(m.get("visual_anchors"));
            if (visuals != null) {
                for (Object o : visuals) {
                    Map<String, Object> vm = MiniJson.asMap(o);
                    if (vm != null) {
                        p.visualAnchors.add(VisualAnchor.fromMap(vm));
                    }
                }
            }
            List<Object> pearls = MiniJson.asList(m.get("clinical_pearls_and_pitfalls"));
            if (pearls != null) {
                for (Object o : pearls) {
                    p.clinicalPearlsAndPitfalls.add(MiniJson.asString(o, ""));
                }
            }
            List<Object> clozes = MiniJson.asList(m.get("cloze_items"));
            if (clozes != null) {
                for (Object o : clozes) {
                    Map<String, Object> cm = MiniJson.asMap(o);
                    if (cm != null) {
                        p.clozeItems.add(ClozeItem.fromMap(cm));
                    }
                }
            }
            List<Object> vigs = MiniJson.asList(m.get("vignette_qas"));
            if (vigs != null) {
                for (Object o : vigs) {
                    Map<String, Object> vm = MiniJson.asMap(o);
                    if (vm != null) {
                        p.vignetteQas.add(VignetteQA.fromMap(vm));
                    }
                }
            }
            return p;
        }

        public Map<String, Object> toMap() {
            Map<String, Object> m = new LinkedHashMap<>();
            m.put("schema_version", schemaVersion);
            m.put("source_kind", sourceKind);
            m.put("source_id", sourceId);
            m.put("source_filename", sourceFilename);
            m.put("title", title);
            m.put("speaker", speaker);
            m.put("topic_bucket", topicBucket);
            m.put("executive_summary", executiveSummary);
            m.put("needs_visual_review", Boolean.valueOf(needsVisualReview));
            m.put("visual_review_reason", visualReviewReason);

            List<Object> out = new ArrayList<>();
            for (OutlineSection s : outline) out.add(s.toMap());
            m.put("outline", out);
            m.put("clinical_rules_cutoffs_and_trials", new ArrayList<Object>(clinicalRulesCutoffsAndTrials));

            List<Object> locs = new ArrayList<>();
            for (LocalizationChain l : localizationChains) locs.add(l.toMap());
            m.put("localization_chains", locs);

            List<Object> protos = new ArrayList<>();
            for (OrderedProtocol p : orderedProtocols) protos.add(p.toMap());
            m.put("ordered_protocols", protos);

            List<Object> comps = new ArrayList<>();
            for (ComparisonRow r : comparisonTable) comps.add(r.toMap());
            m.put("comparison_table", comps);

            List<Object> vis = new ArrayList<>();
            for (VisualAnchor v : visualAnchors) vis.add(v.toMap());
            m.put("visual_anchors", vis);
            m.put("clinical_pearls_and_pitfalls", new ArrayList<Object>(clinicalPearlsAndPitfalls));

            List<Object> clz = new ArrayList<>();
            for (ClozeItem c : clozeItems) clz.add(c.toMap());
            m.put("cloze_items", clz);

            List<Object> vgs = new ArrayList<>();
            for (VignetteQA v : vignetteQas) vgs.add(v.toMap());
            m.put("vignette_qas", vgs);
            return m;
        }
    }

    public static final class ManifestEntry {
        public String sourceId = "";
        public String sourceKind = "youtube_url";
        public String canonicalUrl = "";
        public String driveFileId = "";
        public String sourceFilename = "";
        public String localPath = "";
        public int playlistIndex = 1;
        public String label = "";
        public String sectionTag = "";
        public Integer durationSec = null;
        public String status = "PENDING";
        public boolean needsVisualReview = false;
        public String visualReviewReason = "";
        public boolean pendingRepair = false;
        public String activeEngine = "";
        public String activeModel = "";
        public String activeCachePath = "";
        public String transcriptPath = "";
        public String error = "";
        public List<String> validationWarnings = new ArrayList<>();

        public static ManifestEntry fromMap(Map<String, Object> m) {
            ManifestEntry e = new ManifestEntry();
            e.sourceId = MiniJson.asString(m.get("source_id"), "");
            e.sourceKind = MiniJson.asString(m.get("source_kind"), "youtube_url");
            e.canonicalUrl = MiniJson.asString(m.get("canonical_url"), "");
            e.driveFileId = MiniJson.asString(m.get("drive_file_id"), "");
            e.sourceFilename = MiniJson.asString(m.get("source_filename"), "");
            e.localPath = MiniJson.asString(m.get("local_path"), "");
            Integer idx = MiniJson.asIntOrNull(m.get("playlist_index"));
            e.playlistIndex = idx == null ? 1 : idx.intValue();
            e.label = MiniJson.asString(m.get("label"), "");
            e.sectionTag = MiniJson.asString(m.get("section_tag"), "");
            e.durationSec = MiniJson.asIntOrNull(m.get("duration_sec"));
            e.status = MiniJson.asString(m.get("status"), "PENDING");
            e.needsVisualReview = MiniJson.asBool(m.get("needs_visual_review"), false);
            e.visualReviewReason = MiniJson.asString(m.get("visual_review_reason"), "");
            e.pendingRepair = MiniJson.asBool(m.get("pending_repair"), false);
            e.activeEngine = MiniJson.asString(m.get("active_engine"), "");
            e.activeModel = MiniJson.asString(m.get("active_model"), "");
            e.activeCachePath = MiniJson.asString(m.get("active_cache_path"), "");
            e.transcriptPath = MiniJson.asString(m.get("transcript_path"), "");
            e.error = MiniJson.asString(m.get("error"), "");
            List<Object> w = MiniJson.asList(m.get("validation_warnings"));
            if (w != null) {
                for (Object o : w) {
                    e.validationWarnings.add(MiniJson.asString(o, ""));
                }
            }
            return e;
        }

        public Map<String, Object> toMap() {
            Map<String, Object> m = new LinkedHashMap<>();
            m.put("source_id", sourceId);
            m.put("source_kind", sourceKind);
            m.put("canonical_url", canonicalUrl);
            m.put("drive_file_id", driveFileId);
            m.put("source_filename", sourceFilename);
            m.put("local_path", localPath);
            m.put("playlist_index", Integer.valueOf(playlistIndex));
            m.put("label", label);
            m.put("section_tag", sectionTag);
            m.put("duration_sec", durationSec);
            m.put("status", status);
            m.put("needs_visual_review", Boolean.valueOf(needsVisualReview));
            m.put("visual_review_reason", visualReviewReason);
            m.put("pending_repair", Boolean.valueOf(pendingRepair));
            m.put("active_engine", activeEngine);
            m.put("active_model", activeModel);
            m.put("active_cache_path", activeCachePath);
            m.put("transcript_path", transcriptPath);
            m.put("error", error);
            m.put("validation_warnings", new ArrayList<Object>(validationWarnings));
            return m;
        }
    }

    public static final class ApprovalRecord {
        public String guid = "";
        public String itemKind = "cloze";
        public String anchorKey = "";
        public String decision = "approved";
        public String overrideText = "";
        public String overrideExtra = "";
        public List<String> quarantineReasons = new ArrayList<>();
        public String source = "mobile_app";
        public String reviewedAt = "";

        public static ApprovalRecord fromMap(Map<String, Object> m) {
            ApprovalRecord r = new ApprovalRecord();
            r.guid = MiniJson.asString(m.get("guid"), "");
            r.itemKind = MiniJson.asString(m.get("item_kind"), "cloze");
            r.anchorKey = MiniJson.asString(m.get("anchor_key"), "");
            r.decision = MiniJson.asString(m.get("decision"), "approved");
            r.overrideText = MiniJson.asString(m.get("override_text"), "");
            r.overrideExtra = MiniJson.asString(m.get("override_extra"), "");
            List<Object> q = MiniJson.asList(m.get("quarantine_reasons"));
            if (q != null) {
                for (Object o : q) {
                    r.quarantineReasons.add(MiniJson.asString(o, ""));
                }
            }
            r.source = MiniJson.asString(m.get("source"), "mobile_app");
            r.reviewedAt = MiniJson.asString(m.get("reviewed_at"), "");
            return r;
        }

        public Map<String, Object> toMap() {
            Map<String, Object> m = new LinkedHashMap<>();
            m.put("guid", guid);
            m.put("item_kind", itemKind);
            m.put("anchor_key", anchorKey);
            m.put("decision", decision);
            m.put("override_text", overrideText);
            m.put("override_extra", overrideExtra);
            m.put("quarantine_reasons", new ArrayList<Object>(quarantineReasons));
            m.put("source", source);
            m.put("reviewed_at", reviewedAt);
            return m;
        }
    }

    public static final class ExportOptions {
        public String deckRoot = "Neurology";
        public String clozeNotetype = "Cloze";
        public String basicNotetype = "Basic";
        public boolean includeProtocolCards = true;
        public boolean includeLocalizationCards = false;
        public boolean remnoteUseEcd = true;
        public boolean remnotePerLecture = false;
        public int notebooklmWordCap = 400000;
        public boolean notebooklmIncludeQa = false;
        public boolean notebooklmIncludeTranscripts = false;
        public String topicFilter = "";
    }

    public static final class SourceLink {
        public String sourceId;
        public String sourceKind;
        public String url;
        public String label;
        public String timestamp;
        public int seconds;

        public SourceLink(String sourceId, String sourceKind, String url, String label, String timestamp, int seconds) {
            this.sourceId = sourceId;
            this.sourceKind = sourceKind;
            this.url = url;
            this.label = label;
            this.timestamp = timestamp;
            this.seconds = seconds;
        }

        public String markdown() {
            return (url != null && !url.isEmpty()) ? "[" + label + "](" + url + ")" : label;
        }
    }

    public static final class ResolvedCloze {
        public String guid;
        public String anchorKey;
        public String sourceId;
        public String topicBucket;
        public String clozeText;
        public String extraDetail;
        public String evidenceQuote;
        public String sourceModality;
        public String timestamp;
        public String linkedVisualTimestamp;
        public List<String> tags;
        public String confidence;
        public boolean isApprovedOverride;
        public SourceLink sourceLink;
        public List<String> secondaryGuids = new ArrayList<>();
        public List<SourceLink> secondaryLinks = new ArrayList<>();
        public boolean isDuplicate;
        public String duplicateOfGuid = "";
        public String duplicateOfLabel = "";
    }

    public static final class ResolvedVignette {
        public String guid;
        public String anchorKey;
        public String sourceId;
        public String topicBucket;
        public String stem;
        public String question;
        public String answer;
        public String localizationAndRationale;
        public String evidenceQuote;
        public String sourceModality;
        public String timestamp;
        public String linkedVisualTimestamp;
        public List<String> tags;
        public String confidence;
        public boolean isApprovedOverride;
        public SourceLink sourceLink;
        public List<String> secondaryGuids = new ArrayList<>();
        public List<SourceLink> secondaryLinks = new ArrayList<>();
        public boolean isDuplicate;
        public String duplicateOfGuid = "";
        public String duplicateOfLabel = "";
    }

    public static final class ResolvedProtocol {
        public String guid;
        public String anchorKey;
        public String sourceId;
        public String topicBucket;
        public String title;
        public String triggerContext;
        public List<String> steps;
        public String evidenceQuote;
        public String timestamp;
        public List<String> tags;
        public String confidence;
        public boolean isApprovedOverride;
        public SourceLink sourceLink;
        public List<String> secondaryGuids = new ArrayList<>();
        public List<SourceLink> secondaryLinks = new ArrayList<>();
        public boolean isDuplicate;
        public String duplicateOfGuid = "";
        public String duplicateOfLabel = "";
    }

    public static final class ResolvedLocalization {
        public String guid;
        public String anchorKey;
        public String sourceId;
        public String topicBucket;
        public String syndromeOrPresentation;
        public String affectedStructures;
        public String neuraxisLevel;
        public String vascularOrAnatomicCorrelate;
        public String keyRuleInOut;
        public String evidenceQuote;
        public String timestamp;
        public List<String> tags;
        public String confidence;
        public boolean isApprovedOverride;
        public SourceLink sourceLink;
        public List<String> secondaryGuids = new ArrayList<>();
        public List<SourceLink> secondaryLinks = new ArrayList<>();
        public boolean isDuplicate;
        public String duplicateOfGuid = "";
        public String duplicateOfLabel = "";
    }

    public static final class ResolvedComparison {
        public String guid;
        public String anchorKey;
        public String sourceId;
        public String topicBucket;
        public String tableGroup;
        public String entity;
        public String localizationOrMechanism;
        public String hallmarkFeatures;
        public String workupAndImaging;
        public String managementAndPitfalls;
        public String evidenceQuote;
        public String sourceModality;
        public String timestamp;
        public String confidence;
        public boolean isApprovedOverride;
        public SourceLink sourceLink;
        public List<String> secondaryGuids = new ArrayList<>();
        public List<SourceLink> secondaryLinks = new ArrayList<>();
        public boolean isDuplicate;
        public String duplicateOfGuid = "";
        public String duplicateOfLabel = "";
    }

    public static final class ResolvedLecture {
        public ManifestEntry entry;
        public StudyPack pack;
        public String topicBucket;
        public boolean freeTextGated;
        public int pendingQuarantineCount;
        public String transcriptText = "";
        public String masterSynthesisText = "";
        public List<ResolvedCloze> clozes = new ArrayList<>();
        public List<ResolvedVignette> vignettes = new ArrayList<>();
        public List<ResolvedProtocol> protocols = new ArrayList<>();
        public List<ResolvedLocalization> localizations = new ArrayList<>();
        public List<ResolvedComparison> comparisons = new ArrayList<>();
    }

    public static final class ConflictCitation {
        public String sourceId;
        public String lectureTitle;
        public String topicBucket;
        public String valueText;
        public String contextQuote;
        public String timestamp;

        public ConflictCitation(
                String sourceId,
                String lectureTitle,
                String topicBucket,
                String valueText,
                String contextQuote,
                String timestamp
        ) {
            this.sourceId = sourceId;
            this.lectureTitle = lectureTitle;
            this.topicBucket = topicBucket;
            this.valueText = valueText;
            this.contextQuote = contextQuote;
            this.timestamp = timestamp;
        }
    }

    public static final class ClinicalConflict {
        public String entityKey;
        public String topicBucket;
        public String unitKind;
        public List<String> distinctValues = new ArrayList<>();
        public List<ConflictCitation> citations = new ArrayList<>();
    }

    public static final class ExportDataset {
        public List<ResolvedLecture> lectures = new ArrayList<>();
        public List<ClinicalConflict> conflicts = new ArrayList<>();
        public List<String> warnings = new ArrayList<>();
    }
}

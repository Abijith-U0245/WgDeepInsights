import { createFileRoute, useNavigate } from "@tanstack/react-router";
import { useQueryClient } from "@tanstack/react-query";
import { useEffect, useMemo, useState } from "react";
import { motion, AnimatePresence } from "motion/react";
import {
  AlertTriangle,
  ArrowLeft,
  ArrowRight,
  Camera,
  Check,
  CheckCircle2,
  Cpu,
  FileText,
  Info,
  Loader2,
  PlayCircle,
  RotateCcw,
  Ruler,
  Scan,
  ScanEye,
  ScanLine,
  ShieldAlert,
  Trash2,
  Wifi,
  WifiOff,
  XCircle,
} from "lucide-react";
import { toast } from "sonner";

import { AppShell } from "@/components/layout/AppShell";
import { SectionCard } from "@/components/common/SectionCard";
import { StatusBadge } from "@/components/common/StatusBadge";
import { PartImage } from "@/components/common/PartImage";
import { LatencyPanel } from "@/components/common/LatencyPanel";
import { ModelAccuracyPanel } from "@/components/common/ModelAccuracyPanel";
import { Button } from "@/components/ui/button";
import { Textarea } from "@/components/ui/textarea";
import { Label } from "@/components/ui/label";
import { Input } from "@/components/ui/input";
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from "@/components/ui/select";
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog";
import { useAuth } from "@/hooks/useAuth";
import { useModels, useParts, useSpecifications } from "@/hooks/useInspectionData";
import { supabase } from "@/integrations/supabase/client";
import { uploadFile } from "@/lib/storage";
import { cn } from "@/lib/utils";
import {
  checkBackendHealth,
  measureStreamUrl,
  inspectStreamUrl,
  topStreamUrl,
  sideStreamUrl,
  rightStreamUrl,
  topCaptureUrl,
  sideCaptureUrl,
  rightCaptureUrl,
  dualCaptureUrl,
  runFullTest,
  runBatchTest,
  processPair,
  toSupabaseMeasurement,
  toSupabaseDefect,
  type ModelAccuracy,
  type RunTestResult,
  type RunBatchTestResult,
} from "@/services/inspectionApi";

type SearchParams = {
  part?: string | undefined;
};

export const Route = createFileRoute("/_authenticated/inspection/new")({
  validateSearch: (search: Record<string, unknown>): SearchParams => ({
    part: typeof search["part"] === "string" ? (search["part"] as string) : undefined,
  }),
  head: () => ({
    meta: [
      { title: "New Inspection — WGDeepInsight | WG Tech" },
      {
        name: "description",
        content:
          "Guided four-step inspection: part selection, AI model, specification review, capture and analysis.",
      },
      { property: "og:title", content: "New Inspection — WGDeepInsight" },
      {
        property: "og:description",
        content: "Capture frames and run dimensional plus surface defect analysis.",
      },
    ],
  }),
  component: NewInspectionPage,
});

const STEPS = [
  { label: "Select Part", icon: ScanLine },
  { label: "Capture & Inspect", icon: Camera },
];

// ── CameraFeedSlot ─────────────────────────────────────────────────────────
// Dedicated component for each camera feed.
// • Loads the MJPEG stream eagerly (no browser lazy-load delay).
// • Shows a live-indicator overlay once the first frame arrives.
// • On network error, retries automatically every 3 s so CAM 3
//   (or any camera that takes longer to initialise) becomes visible
//   as soon as the backend stream is ready.
// • Offline / "not visible" state falls back to a graceful placeholder.
function CameraFeedSlot({
  label,
  url,
  accent,
  backendOnline,
}: {
  label: string;
  url: string;
  accent: string;
  backendOnline: boolean;
}) {
  const [loaded, setLoaded] = useState(false);
  const [error, setError]   = useState(false);
  // Key forces a fresh <img> mount on each retry, clearing the stale error.
  const [retryKey, setRetryKey] = useState(0);

  // Auto-retry on error — MJPEG streams sometimes need a moment to start.
  useEffect(() => {
    if (!error) return;
    const timer = setTimeout(() => {
      setError(false);
      setLoaded(false);
      setRetryKey((k) => k + 1);
    }, 3000);
    return () => clearTimeout(timer);
  }, [error]);

  // Reset loaded/error state whenever the URL or online status changes.
  useEffect(() => {
    setLoaded(false);
    setError(false);
    setRetryKey((k) => k + 1);
  }, [url, backendOnline]);

  return (
    <div
      className={`relative h-[300px] w-full overflow-hidden rounded-xl border-2 ${accent} bg-slate-950 flex items-center justify-center shadow-inner`}
    >
      {backendOnline ? (
        <>
          {/* MJPEG stream — load eagerly, no lazy decode lag */}
          <img
            key={`${url}-${retryKey}`}
            src={url}
            alt={`${label} live feed`}
            loading="eager"
            decoding="async"
            fetchPriority="high"
            className={`h-full w-full object-contain bg-slate-950 transition-opacity duration-300 ${loaded ? "opacity-100" : "opacity-0"}`}
            onLoad={() => { setLoaded(true); setError(false); }}
            onError={() => { setLoaded(false); setError(true); }}
          />
          {/* Spinner shown while stream is connecting */}
          {!loaded && !error && (
            <div className="absolute inset-0 flex flex-col items-center justify-center gap-2 bg-slate-950">
              <Loader2 className="size-6 animate-spin text-muted-foreground/50" />
              <p className="text-[10px] text-muted-foreground/50">Connecting…</p>
            </div>
          )}
          {/* Retry overlay shown on stream error */}
          {error && (
            <div className="absolute inset-0 flex flex-col items-center justify-center gap-2 bg-slate-950">
              <WifiOff className="size-6 text-muted-foreground/40" />
              <p className="text-[10px] text-muted-foreground/50">Retrying…</p>
            </div>
          )}
          {/* Live indicator dot — placed top-right to avoid overlapping in-video label */}
          {loaded && (
            <div className="absolute top-2.5 right-2.5 flex items-center gap-1.5 rounded-full border border-emerald-500/30 bg-slate-900/80 px-2 py-0.5 backdrop-blur-sm shadow-sm">
              <span className="relative flex size-2">
                <span className="animate-ping absolute inline-flex h-full w-full rounded-full bg-emerald-400 opacity-75" />
                <span className="relative inline-flex size-2 rounded-full bg-emerald-500" />
              </span>
              <span className="text-[9px] font-bold uppercase tracking-widest text-emerald-400">LIVE</span>
            </div>
          )}
        </>
      ) : (
        <div className="flex h-full w-full flex-col items-center justify-center gap-2 border border-dashed border-border bg-muted/20 px-4">
          <Camera className="size-8 text-muted-foreground/30" />
          <p className="text-center text-xs text-muted-foreground/60">Backend offline</p>
        </div>
      )}
      {/* Label pill at bottom */}
      <div className="absolute inset-x-0 bottom-0 flex items-center justify-center bg-slate-950/80 py-2 backdrop-blur-sm">
        <span className="text-[10px] font-bold uppercase tracking-widest text-muted-foreground">
          {label}
        </span>
      </div>
    </div>
  );
}

function NewInspectionPage() {
  const { part: searchPart } = Route.useSearch();
  const navigate = useNavigate();
  const queryClient = useQueryClient();
  const { user, isManager } = useAuth();

  const [step, setStep] = useState(0);
  const [partId, setPartId] = useState<string>("");
  const [modelId, setModelId] = useState<string>("");
  const [area, setArea] = useState("Line A");
  const [shift, setShift] = useState("A");
  const [remarks, setRemarks] = useState("");

  useEffect(() => {
    if (isManager) {
      navigate({ to: "/dashboard", replace: true });
    }
  }, [isManager, navigate]);

  // Backend connection status
  const [backendStatus, setBackendStatus] = useState<"ready" | "demo" | "offline" | "checking">("checking");

  // Captured runs list (combining both measure and inspect)
  const [testRuns, setTestRuns] = useState<RunTestResult[]>([]);
  const [running, setRunning] = useState<"inspect" | "save" | null>(null);

  // Session-level accuracy tracking
  const [sessionAccuracy, setSessionAccuracy] = useState<ModelAccuracy>({
    top_conf: 0, side_conf: 0, avg_conf: 0,
  });

  // Selected run index for detail view
  const [selectedRunIdx, setSelectedRunIdx] = useState<number>(0);

  // Toggle for images in detail view: "measure" or "inspect" (defect)
  const [detailImageMode, setDetailImageMode] = useState<"measure" | "inspect">("measure");

  // Live feed stream mode (measure or inspect)
  const [feedMode, setFeedMode] = useState<"measure" | "inspect">("measure");

  // Dialog state for specifications popup
  const [activeSpecPart, setActiveSpecPart] = useState<any | null>(null);
  const [isSpecDialogOpen, setIsSpecDialogOpen] = useState(false);

  const { data: parts = [], error: partsError, isLoading: partsLoading } = useParts();
  const part = parts.find((p) => p.id === partId);

  const activePartName = useMemo(() => {
    if (part?.part_name) return part.part_name;
    const match = parts.find(
      (p) =>
        p.id === partId ||
        p.id === searchPart ||
        p.part_name.toLowerCase().replace(/[^a-z0-9]/g, "") === (searchPart || partId).toLowerCase().replace(/[^a-z0-9]/g, "") ||
        p.part_name.toLowerCase().includes((searchPart || partId).toLowerCase())
    );
    if (match) return match.part_name;
    return searchPart || "capnut";
  }, [part, parts, partId, searchPart]);

  const { data: models = [], error: modelsError, isLoading: modelsLoading } = useModels(undefined, activePartName);
  const { data: specs = [], error: specsError, isLoading: specsLoading } = useSpecifications(partId || undefined, activePartName);

  // Auto-select part from URL query param (e.g. from Dashboard Inspect button) and jump straight to step 1
  useEffect(() => {
    if (!searchPart) return;
    const match = parts.find(
      (p) =>
        p.id === searchPart ||
        p.part_name.toLowerCase().replace(/[^a-z0-9]/g, "") === searchPart.toLowerCase().replace(/[^a-z0-9]/g, "") ||
        p.part_name.toLowerCase().includes(searchPart.toLowerCase()) ||
        searchPart.toLowerCase().includes(p.part_name.toLowerCase())
    );
    if (match) {
      setPartId(match.id);
    } else {
      setPartId(searchPart);
    }
    setStep(1); // Jump directly to camera inspection feed!
  }, [searchPart, parts]);

  // Auto-select model ID in background
  useEffect(() => {
    if (partId && models.length > 0) {
      const matchingModel = models.find((m) => m.part_id === partId);
      if (matchingModel) {
        setModelId(matchingModel.id);
      } else {
        setModelId(`${partId}-unified`);
      }
    }
  }, [partId, models]);

  // Check backend health when entering step 1
  useEffect(() => {
    if (step !== 1) return;
    setBackendStatus("checking");
    checkBackendHealth().then(setBackendStatus);
  }, [step]);

  // Independent captured snapshot states (max 5 for Top, max 5 for Side)
  interface SnapshotItem {
    id: string;
    timestamp: string;
    preview: string;
    visPreview?: string;
  }
  const [topSnapshots, setTopSnapshots] = useState<SnapshotItem[]>([]);
  const [sideSnapshots, setSideSnapshots] = useState<SnapshotItem[]>([]);
  const [rightSnapshots, setRightSnapshots] = useState<SnapshotItem[]>([]);
  const [batchResult, setBatchResult] = useState<RunBatchTestResult | null>(null);

  // Reset results if part changes
  useEffect(() => {
    setTestRuns([]);
    setSelectedRunIdx(0);
    setTopSnapshots([]);
    setSideSnapshots([]);
    setRightSnapshots([]);
    setBatchResult(null);
  }, [partId]);

  // ── 2-Step Inspection Workflow State ──────────────────────────────────────────
  // Pass 1: 3 images (Top + Left Side + Right Side)
  // Pass 2: 3 images (Top + Left Side + Right Side)
  // Both sets are evaluated for visual (YOLO) and dimensional measurement inspection.
  const completedPasses = Math.min(topSnapshots.length, sideSnapshots.length, rightSnapshots.length);

  async function captureAllThreeCameras(): Promise<{
    top: string;
    side: string;
    right: string;
    visTop?: string;
    visSide?: string;
    visRight?: string;
  } | null> {
    const ts = Date.now();
    const pName = activePartName;

    const fetchB64 = async (url: string) => {
      const res = await fetch(`${url}?t=${ts}`);
      if (!res.ok) throw new Error(`Camera fetch status: ${res.status}`);
      const blob = await res.blob();
      return new Promise<string>((resolve, reject) => {
        const reader = new FileReader();
        reader.onloadend = () => resolve(reader.result as string);
        reader.onerror = reject;
        reader.readAsDataURL(blob);
      });
    };

    try {
      const [topB64, sideB64, rightB64] = await Promise.all([
        fetchB64(topCaptureUrl(pName)),
        fetchB64(sideCaptureUrl(pName)),
        fetchB64(rightCaptureUrl(pName)),
      ]);

      const timeStr = new Date().toLocaleTimeString();
      setTopSnapshots((prev) => [...prev, { id: `top-${ts}`, timestamp: timeStr, preview: topB64 }]);
      setSideSnapshots((prev) => [...prev, { id: `side-${ts}`, timestamp: timeStr, preview: sideB64 }]);
      setRightSnapshots((prev) => [...prev, { id: `right-${ts}`, timestamp: timeStr, preview: rightB64 }]);

      return { top: topB64, side: sideB64, right: rightB64 };
    } catch (err) {
      console.error("Camera capture error:", err);
      toast.error("Could not capture from all 3 cameras. Ensure backend is running.", { duration: 2000 });
      return null;
    }
  }

  async function handleCaptureSnapshot() {
    if (completedPasses >= 2) {
      toast.info("Maximum limit of 2 passes (6 images) reached. Click Inspect to evaluate or Reset to restart.");
      return;
    }
    const snap = await captureAllThreeCameras();
    if (snap) {
      toast.success(`Pass ${completedPasses + 1}/2 captured from all 3 cameras!`, { duration: 1500 });
    }
  }

  function removeTopSnapshot(id: string) {
    setTopSnapshots((prev) => prev.filter((item) => item.id !== id));
    toast.info("Snapshot removed", { duration: 1000 });
  }

  function removeSideSnapshot(id: string) {
    setSideSnapshots((prev) => prev.filter((item) => item.id !== id));
    toast.info("Snapshot removed", { duration: 1000 });
  }

  function removeRightSnapshot(id: string) {
    setRightSnapshots((prev) => prev.filter((item) => item.id !== id));
    toast.info("Snapshot removed", { duration: 1000 });
  }

  function clearTopSnapshots() {
    setTopSnapshots([]);
    toast.info("Top snapshots cleared", { duration: 1000 });
  }

  function clearSideSnapshots() {
    setSideSnapshots([]);
    toast.info("Side snapshots cleared", { duration: 1000 });
  }

  function clearRightSnapshots() {
    setRightSnapshots([]);
    toast.info("Right snapshots cleared", { duration: 1000 });
  }

  function clearAllSnapshots() {
    setTopSnapshots([]);
    setSideSnapshots([]);
    setRightSnapshots([]);
    setBatchResult(null);
    toast.info("All snapshots cleared", { duration: 1000 });
  }

  async function handleInspectPart() {
    // If inspection already ran and user clicks again, reset to start fresh 2-pass test
    if (batchResult || completedPasses >= 2) {
      setTopSnapshots([]);
      setSideSnapshots([]);
      setRightSnapshots([]);
      setBatchResult(null);
      toast.info("Starting fresh inspection. Press Inspect for Pass 1.", { duration: 2000 });
      return;
    }

    // ── PRESS 1: Capture Pass 1 (3 images: Top, Left, Right) ──
    if (completedPasses === 0) {
      setRunning("inspect");
      try {
        const snap = await captureAllThreeCameras();
        if (snap) {
          toast.success("Pass 1 of 2 captured (Top + 2 Sides)! Please reposition/rotate part and press Inspect for Pass 2.", {
            duration: 4000,
          });
        }
      } finally {
        setRunning(null);
      }
      return;
    }

    // ── PRESS 2: Capture Pass 2 (3 images) & Run Inspection on BOTH Sets ──
    if (completedPasses === 1) {
      setRunning("inspect");
      try {
        const snap2 = await captureAllThreeCameras();
        if (!snap2) return;

        // Gather both sets (Pass 1 and Pass 2)
        const topImgs   = [...topSnapshots.map((s) => s.preview), snap2.top];
        const sideImgs  = [...sideSnapshots.map((s) => s.preview), snap2.side];
        const rightImgs = [...rightSnapshots.map((s) => s.preview), snap2.right];

        toast.info("Analyzing both sets for dimensional measurements & visual defects...", { duration: 1500 });

        const bRes = await runBatchTest(activePartName, 2, topImgs, sideImgs, rightImgs);
        setBatchResult(bRes);
        toast.success("Inspection verified! Both passes evaluated.", { duration: 2500 });
      } catch (err) {
        toast.error(err instanceof Error ? err.message : "Inspection failed", { duration: 2500 });
      } finally {
        setRunning(null);
      }
      return;
    }
  }

  const snapshotEntries = useMemo(() => {
    return testRuns.flatMap((run, runIndex) => {
      const entries: Array<{ id: string; runIndex: number; camera: "top" | "side"; preview: string }> = [];

      if (run.top_measure_b64) {
        entries.push({
          id: `run-${runIndex}-top-measure`,
          runIndex,
          camera: "top",
          preview: `data:image/jpeg;base64,${run.top_measure_b64}`,
        });
      }
      if (run.side_measure_b64) {
        entries.push({
          id: `run-${runIndex}-side-measure`,
          runIndex,
          camera: "side",
          preview: `data:image/jpeg;base64,${run.side_measure_b64}`,
        });
      }
      if (run.top_inspect_b64) {
        entries.push({
          id: `run-${runIndex}-top-inspect`,
          runIndex,
          camera: "top",
          preview: `data:image/jpeg;base64,${run.top_inspect_b64}`,
        });
      }
      if (run.side_inspect_b64) {
        entries.push({
          id: `run-${runIndex}-side-inspect`,
          runIndex,
          camera: "side",
          preview: `data:image/jpeg;base64,${run.side_inspect_b64}`,
        });
      }

      return entries;
    });
  }, [testRuns]);

  const totalCapturedCount = snapshotEntries.length;

  function removeSnapshot(id: string) {
    const target = snapshotEntries.find((entry) => entry.id === id);
    if (!target) return;

    setTestRuns((prev) =>
      prev.map((run, runIndex) => {
        if (runIndex !== target.runIndex) return run;

        const next = { ...run };

        if (target.camera === "top") {
          if (id.endsWith("-top-measure")) next.top_measure_b64 = "";
          if (id.endsWith("-top-inspect")) next.top_inspect_b64 = "";
        }

        if (target.camera === "side") {
          if (id.endsWith("-side-measure")) next.side_measure_b64 = "";
          if (id.endsWith("-side-inspect")) next.side_inspect_b64 = "";
        }

        return next;
      }),
    );
  }

  function handleVerifyInspection() {
    if (totalCapturedCount === 0) {
      toast.error("Capture at least one image before verifying the inspection.");
      return;
    }

    toast.success("Inspection verified.");
  }

  // Compile final results across all captured runs
  const allMeasurements = useMemo(() => testRuns.flatMap((r) => r.measurements), [testRuns]);
  const allDefects = useMemo(() => testRuns.flatMap((r) => r.defects), [testRuns]);

  const allMeasuresPass = useMemo(() => 
    allMeasurements.length > 0 ? allMeasurements.every((m) => m.pass) : true
  , [allMeasurements]);
  
  const hasDefects = useMemo(() => allDefects.length > 0, [allDefects]);
  
  const finalStatus = useMemo(() => {
    if (batchResult) return batchResult.verdict;
    if (testRuns.length > 0) return allMeasuresPass && !hasDefects ? "ok" : "reject";
    return null;
  }, [batchResult, testRuns, allMeasuresPass, hasDefects]);

  const canNext = [Boolean(partId), false][step];

  const activeSpecs = useMemo(() => {
    if (!activeSpecPart) return [];
    const partSpecs = specs.filter((s) => s.part_id === activeSpecPart.id);
    if (partSpecs.length > 0) return partSpecs;

    const staticSpecs = [
      { id: "c1", part_id: "part-1", parameter: "OD - Across Flats (hex)", expected_value: 36, tolerance: 0, unit: "mm", notes: "+0 / -0.62" },
      { id: "c2", part_id: "part-1", parameter: "OD - Across Corners (hex max)", expected_value: 39, tolerance: 0, unit: "mm", notes: "" },
      { id: "c3", part_id: "part-1", parameter: "Overall Height", expected_value: 17.5, tolerance: 0, unit: "mm", notes: "+0 / -0.1" },
      { id: "c4", part_id: "part-1", parameter: "ID - Internal Thread", expected_value: 16, tolerance: 0, unit: "mm", notes: "M16 x 1.5 blind end" },
      { id: "c5", part_id: "part-1", parameter: "Bore Step Ø1", expected_value: 17.15, tolerance: 0.20, unit: "mm", notes: "" },
      { id: "c6", part_id: "part-1", parameter: "Bore Step Ø2", expected_value: 14.575, tolerance: 0.075, unit: "mm", notes: "" },
      { id: "c7", part_id: "part-1", parameter: "Bore Step Ø3", expected_value: 10.675, tolerance: 0.075, unit: "mm", notes: "" },
      { id: "c8", part_id: "part-1", parameter: "Bore Step Ø4 (thread minor)", expected_value: 9.575, tolerance: 0.075, unit: "mm", notes: "" },
      { id: "c9", part_id: "part-1", parameter: "Boss / Collar OD (Detail Y)", expected_value: 21.9, tolerance: 0, unit: "mm", notes: "" },
      { id: "c10", part_id: "part-1", parameter: "Boss / Collar ID (Detail Y)", expected_value: 7.8, tolerance: 0, unit: "mm", notes: "" },
      { id: "c11", part_id: "part-1", parameter: "Shoulder OD (Section G-G)", expected_value: 34.7, tolerance: 0, unit: "mm", notes: "" },
      { id: "c12", part_id: "part-1", parameter: "Male Thread Boss Diameter", expected_value: 25.40, tolerance: 0.05, unit: "mm", notes: "" },
      { id: "c13", part_id: "part-1", parameter: "Male Thread", expected_value: 28.57, tolerance: 0, unit: "mm", notes: "1-1/8\"-12 UNF" },
      { id: "c14", part_id: "part-1", parameter: "Small Hole Diameter", expected_value: 4.6, tolerance: 0, unit: "mm", notes: "" },
      { id: "s1", part_id: "part-2", parameter: "Overall Length", expected_value: 38.10, tolerance: 0.8, unit: "mm", notes: "" },
      { id: "s2", part_id: "part-2", parameter: "Metal-End Length", expected_value: 11.60, tolerance: 0.8, unit: "mm", notes: "" },
      { id: "s3", part_id: "part-2", parameter: "Nut-End Thread Length", expected_value: 19.30, tolerance: 0, unit: "mm", notes: "" },
      { id: "s4", part_id: "part-2", parameter: "Shank OD", expected_value: 7.90, tolerance: 0, unit: "mm", notes: "" },
      { id: "s5", part_id: "part-2", parameter: "Thread (both ends)", expected_value: 7.93, tolerance: 0, unit: "mm", notes: "5/16\"-18 UNC 2A" },
      { id: "a1", part_id: "part-3", parameter: "OD - Across Flats (hex)", expected_value: 27.00, tolerance: 0, unit: "mm", notes: "Both sides" },
      { id: "a2", part_id: "part-3", parameter: "Bore / Pilot ID", expected_value: 19.70, tolerance: 0.1, unit: "mm", notes: "" },
      { id: "a3", part_id: "part-3", parameter: "Groove / Step Width", expected_value: 2.10, tolerance: 0.1, unit: "mm", notes: "" },
      { id: "a4", part_id: "part-3", parameter: "Thread (both sides)", expected_value: 22.00, tolerance: 0, unit: "mm", notes: "M22 x 1.5" },
      { id: "p1", part_id: "part-4", parameter: "OD (Outer Diameter ØA)", expected_value: 11.979, tolerance: 0.021, unit: "mm", notes: "" },
      { id: "p2", part_id: "part-4", parameter: "ID (Through-hole ØD - ×2)", expected_value: 3.20, tolerance: 0, unit: "mm", notes: "" },
      { id: "p3", part_id: "part-4", parameter: "Length (L, overall)", expected_value: 87.60, tolerance: 0.20, unit: "mm", notes: "" },
      { id: "p4", part_id: "part-4", parameter: "Length (C, hole centers)", expected_value: 81.20, tolerance: 0.20, unit: "mm", notes: "" },
      { id: "p5", part_id: "part-4", parameter: "Width/Chamfer (B)", expected_value: 3.20, tolerance: 0, unit: "mm", notes: "" },
    ];
    const nameToId: Record<string, string> = { "capnut": "part-1", "stud": "part-2", "adapter": "part-3", "pin": "part-4" };
    const fallbackId = nameToId[activeSpecPart.part_name.toLowerCase().trim()];
    if (fallbackId) {
      return staticSpecs.filter(s => s.part_id === fallbackId);
    }
    return [];
  }, [activeSpecPart, specs]);

  async function handleSave() {
    if (!user || !finalStatus || (!batchResult && testRuns.length === 0)) return;
    setRunning("save");
    try {
      const now = new Date();
      const dbModelId = models.find((m) => m.id === modelId)?.id || null;
      const dbPartId = partId && !partId.startsWith("part-") ? partId : null;

      const totalDurationMs = testRuns.reduce((acc, r) => acc + r.duration_ms, 0);

      const { data: inspection, error } = await supabase
        .from("inspections")
        .insert({
          inspector_id: user.id,
          part_id: dbPartId,
          model_id: dbModelId,
          inspection_date: now.toISOString().slice(0, 10),
          inspection_time: now.toTimeString().slice(0, 8),
          shift,
          area,
          duration_seconds: Math.round(totalDurationMs / 1000),
          status: finalStatus,
          remarks,
        })
        .select("id, inspection_number")
        .single();
      if (error) throw error;

      const inspectionId = inspection.id as string;

      const finalMeasurements = (batchResult && batchResult.measurements.length > 0)
        ? batchResult.measurements
        : allMeasurements;

      const finalDefects = (batchResult && batchResult.defects.length > 0)
        ? batchResult.defects
        : allDefects;

      if (finalMeasurements.length) {
        await supabase.from("measurement_results").insert(
          finalMeasurements.map((m) => ({
            inspection_id: inspectionId,
            ...toSupabaseMeasurement(m),
          })),
        );
      }
      if (finalDefects.length) {
        await supabase.from("defect_results").insert(
          finalDefects.map((d) => ({
            inspection_id: inspectionId,
            ...toSupabaseDefect(d),
          })),
        );
      }

      // Save captured top, left side, and right side views from all passes
      const imagesToUpload: Array<{ b64: string; type: string }> = [];
      if (batchResult && batchResult.annotated_frames.length > 0) {
        batchResult.annotated_frames.forEach((pair) => {
          if (pair.top_measure_b64) {
            imagesToUpload.push({ b64: pair.top_measure_b64, type: `Pass ${pair.pair_index} Top (Measurement)` });
          }
          if (pair.side_measure_b64) {
            imagesToUpload.push({ b64: pair.side_measure_b64, type: `Pass ${pair.pair_index} Left Side (Measurement)` });
          }
          if (pair.right_measure_b64) {
            imagesToUpload.push({ b64: pair.right_measure_b64, type: `Pass ${pair.pair_index} Right Side (Measurement)` });
          }
          if (pair.top_inspect_b64) {
            imagesToUpload.push({ b64: pair.top_inspect_b64, type: `Pass ${pair.pair_index} Top (Defect)` });
          }
          if (pair.side_inspect_b64) {
            imagesToUpload.push({ b64: pair.side_inspect_b64, type: `Pass ${pair.pair_index} Left Side (Defect)` });
          }
          if (pair.right_inspect_b64) {
            imagesToUpload.push({ b64: pair.right_inspect_b64, type: `Pass ${pair.pair_index} Right Side (Defect)` });
          }
        });
      } else {
        testRuns.forEach((run, idx) => {
          if (run.top_measure_b64) {
            imagesToUpload.push({ b64: run.top_measure_b64, type: `Run ${idx + 1} Top (Measurement)` });
          }
          if (run.side_measure_b64) {
            imagesToUpload.push({ b64: run.side_measure_b64, type: `Run ${idx + 1} Left Side (Measurement)` });
          }
          if (run.top_inspect_b64) {
            imagesToUpload.push({ b64: run.top_inspect_b64, type: `Run ${idx + 1} Top (Defect)` });
          }
          if (run.side_inspect_b64) {
            imagesToUpload.push({ b64: run.side_inspect_b64, type: `Run ${idx + 1} Left Side (Defect)` });
          }
        });
      }

      for (const img of imagesToUpload) {
        if (!img.b64) continue;
        try {
          const rawB64 = img.b64.includes(",") ? img.b64.split(",")[1] : img.b64;
          const dataUrl = `data:image/jpeg;base64,${rawB64}`;
          await supabase.from("captured_images").insert({
            inspection_id: inspectionId,
            image_type: img.type,
            image_url: dataUrl,
          });
        } catch (uploadErr) {
          console.error("Failed to save captured image to database:", img.type, uploadErr);
        }
      }

      await queryClient.invalidateQueries({ queryKey: ["inspections"] });
      toast.success(`Saved ${inspection.inspection_number as string}`);
      void navigate({ to: "/report/$id", params: { id: inspectionId } });
    } catch (e: any) {
      console.error("Save error details:", e);
      toast.error(e?.message || (typeof e === "string" ? e : "Could not save inspection"));
    } finally {
      setRunning(null);
    }
  }

  return (
    <AppShell title="New Inspection" subtitle="Guided measurement and surface check workflow">
      <div className="space-y-5">
        {step === 0 && (
          <SectionCard title="Select part" subtitle="Choose the part family being inspected">
            {partsLoading ? (
              <p className="type-body-m text-muted-foreground animate-pulse py-6">Loading part families from database...</p>
            ) : partsError ? (
              <div className="rounded-xl border border-red-500/20 bg-red-500/10 p-4 text-red-500">
                <p className="type-body-m font-semibold">Failed to load parts:</p>
                <p className="type-body-s mt-1 font-mono">{(partsError as Error)?.message || "Database connection error"}</p>
              </div>
            ) : parts.length === 0 ? (
              <p className="type-body-m text-muted-foreground">
                No parts configured yet. Ask an inspection manager to add parts first.
              </p>
            ) : (
              <div className="grid gap-4 sm:grid-cols-2 xl:grid-cols-3">
                {parts.map((p) => (
                  <div
                    key={p.id}
                    className={cn(
                      "group flex flex-col justify-between rounded-xl border p-4 transition-all relative",
                      partId === p.id
                        ? "border-primary bg-primary-subtle shadow-card"
                        : "border-border bg-background hover:border-brand-blue/40 hover:shadow-card",
                    )}
                  >
                    <button
                      type="button"
                      onClick={() => {
                        setPartId(p.id);
                        setStep(1);
                      }}
                      className="flex gap-4 text-left w-full h-full"
                    >
                      <PartImage
                        partName={p.part_name}
                        refValue={p.reference_image}
                        alt={p.part_name}
                        usePhoto={true}
                        className="size-16 shrink-0 rounded-lg object-contain p-1"
                      />
                      <div className="min-w-0 pr-8">
                        <p className="type-body-m font-semibold text-foreground">{p.part_name}</p>
                        <p className="type-body-s line-clamp-2 text-muted-foreground mt-0.5">
                          {p.description || "No description"}
                        </p>
                      </div>
                      {partId === p.id && <Check className="absolute top-4 right-4 size-5 shrink-0 text-primary" />}
                    </button>
                    <div className="mt-3 pt-3 border-t border-border/40 flex items-center justify-between">
                      <Button
                        variant="ghost"
                        size="sm"
                        className="h-8 text-xs font-semibold hover:bg-muted"
                        onClick={(e) => {
                          e.stopPropagation();
                          setActiveSpecPart(p);
                          setIsSpecDialogOpen(true);
                        }}
                      >
                        <Info className="mr-1 size-3.5" />
                        Specifications
                      </Button>
                    </div>
                  </div>
                ))}
              </div>
            )}
          </SectionCard>
        )}

        {step === 1 && (
          <div className="space-y-5">
            {/* Section 1: Live Inspection Camera (Top full-width row) */}
            <SectionCard
              title="Live Inspection Camera"
              subtitle="CAM 1 / Top view • CAM 2 / Left side view • CAM 3 / Right side view"
              action={
                <div className="flex items-center gap-3">
                  <button
                    id="btn-inspect-part"
                    onClick={handleInspectPart}
                    disabled={running !== null || backendStatus === "offline"}
                    className={cn(
                      "rounded-xl px-5 py-2.5 text-sm font-bold shadow-md transition-all flex items-center gap-2",
                      batchResult
                        ? "bg-slate-700 hover:bg-slate-800 text-white"
                        : completedPasses === 0
                        ? "bg-brand-blue hover:bg-brand-blue/90 text-white ring-2 ring-brand-blue/30 shadow-brand-blue/20"
                        : "bg-emerald-600 hover:bg-emerald-700 text-white animate-pulse ring-2 ring-emerald-400 shadow-emerald-600/30"
                    )}
                  >
                    {running === "inspect" ? (
                      <Loader2 className="size-4 animate-spin" />
                    ) : batchResult ? (
                      <RotateCcw className="size-4" />
                    ) : (
                      <Scan className="size-4" />
                    )}
                    {batchResult
                      ? "Start New Inspection (Reset)"
                      : completedPasses === 0
                      ? "Inspect (Press 1 of 2 — Capture Pass 1)"
                      : "Inspect (Press 2 of 2 — Run Full Analysis)"}
                  </button>

                  <button
                    id="btn-capture-image"
                    onClick={handleCaptureSnapshot}
                    disabled={running !== null || backendStatus === "offline" || completedPasses >= 2}
                    className="rounded-xl border border-border bg-background px-3.5 py-2 text-xs font-semibold text-foreground shadow-sm transition-opacity hover:bg-muted disabled:cursor-not-allowed disabled:opacity-50 flex items-center gap-1.5"
                  >
                    <Camera className="size-3.5" />
                    Capture ({completedPasses}/2 Passes)
                  </button>

                  {(topSnapshots.length > 0 || sideSnapshots.length > 0 || rightSnapshots.length > 0) && (
                    <button
                      type="button"
                      onClick={clearAllSnapshots}
                      className="flex items-center gap-1.5 rounded-xl border border-rose-500/40 bg-rose-500/10 px-3 py-2 text-xs font-semibold text-rose-500 transition-colors hover:bg-rose-500/20"
                    >
                      <Trash2 className="size-3.5" />
                      Reset
                    </button>
                  )}
                </div>
              }
            >
              {/* All 3 cameras — equal 3-column horizontal strip */}
              <div className="grid grid-cols-3 gap-3">
                {[
                  { label: "CAM 1 / TOP VIEW",        url: topStreamUrl(activePartName),   accent: "border-emerald-500/40",  camId: "cam1" },
                  { label: "CAM 2 / LEFT SIDE VIEW",  url: sideStreamUrl(activePartName),  accent: "border-sky-500/40",      camId: "cam2" },
                  { label: "CAM 3 / RIGHT SIDE VIEW", url: rightStreamUrl(activePartName), accent: "border-violet-500/40",   camId: "cam3" },
                ].map((camera) => (
                  <CameraFeedSlot
                    key={camera.camId}
                    label={camera.label}
                    url={camera.url}
                    accent={camera.accent}
                    backendOnline={backendStatus !== "offline"}
                  />
                ))}
              </div>
            </SectionCard>

            {/* Section 2: Captured Snapshots (Middle full-width row) */}
            <SectionCard
              title="Captured Snapshots"
              subtitle="Row 1: CAM 1 (Top) • Row 2: CAM 2 (Left Side) • Row 3: CAM 3 (Right Side) — 2 Passes (6 Images Total)"
              action={
                (topSnapshots.length > 0 || sideSnapshots.length > 0 || rightSnapshots.length > 0) && (
                  <button
                    type="button"
                    onClick={clearAllSnapshots}
                    className="flex items-center gap-1.5 rounded-lg border border-rose-500/40 bg-rose-500/10 px-3 py-1.5 text-xs font-semibold text-rose-500 transition-colors hover:bg-rose-500/20"
                  >
                    <Trash2 className="size-3.5" />
                    Clear All
                  </button>
                )
              }
            >
              <div className="space-y-4">
                {/* Row 1: CAM 1 Top View Snapshots */}
                <div className="rounded-xl border border-border bg-muted/20 px-4 py-3">
                  <div className="flex items-center justify-between gap-2 mb-2">
                    <span className="text-sm font-semibold text-foreground">CAM 1 (TOP)</span>
                    <div className="flex items-center gap-3">
                      <span className="text-xs text-muted-foreground">
                        {topSnapshots.length} / 2 passes
                      </span>
                      {topSnapshots.length > 0 && (
                        <button
                          type="button"
                          onClick={clearTopSnapshots}
                          className="flex items-center gap-1 rounded-md border border-rose-500/30 bg-rose-500/10 px-2 py-0.5 text-xs font-medium text-rose-500 transition-colors hover:bg-rose-500/20"
                        >
                          <Trash2 className="size-3" />
                          Clear Top
                        </button>
                      )}
                    </div>
                  </div>
                  <div className="flex gap-3 overflow-x-auto pb-1">
                    {topSnapshots.length === 0 ? (
                      <div className="flex h-20 w-full items-center justify-center rounded-lg border border-dashed border-border text-sm text-muted-foreground">
                        No top-view snapshots captured yet
                      </div>
                    ) : (
                      topSnapshots.map((item, index) => (
                        <div key={item.id} className="group relative aspect-square h-20 w-20 shrink-0 overflow-hidden rounded-lg border border-border bg-black">
                          <img src={item.preview} alt={`Top snapshot ${index + 1}`} className="size-full object-contain bg-black" />
                          <div className="absolute left-1 bottom-1 rounded bg-black/60 px-1 py-0.5 text-[9px] font-mono text-white">
                            Pass #{index + 1}
                          </div>
                          <button
                            type="button"
                            onClick={() => removeTopSnapshot(item.id)}
                            className="absolute right-1 top-1 flex size-5 items-center justify-center rounded-full bg-rose-600 text-white shadow transition-opacity hover:bg-rose-700"
                            aria-label="Remove top snapshot"
                          >
                            <XCircle className="size-3.5" />
                          </button>
                        </div>
                      ))
                    )}
                  </div>
                </div>

                {/* Row 2: CAM 2 Left Side View Snapshots */}
                <div className="rounded-xl border border-border bg-muted/20 px-4 py-3">
                  <div className="flex items-center justify-between gap-2 mb-2">
                    <span className="text-sm font-semibold text-foreground">CAM 2 (LEFT SIDE)</span>
                    <div className="flex items-center gap-3">
                      <span className="text-xs text-muted-foreground">{sideSnapshots.length} / 2 passes</span>
                      {sideSnapshots.length > 0 && (
                        <button type="button" onClick={clearSideSnapshots} className="flex items-center gap-1 rounded-md border border-rose-500/30 bg-rose-500/10 px-2 py-0.5 text-xs font-medium text-rose-500 transition-colors hover:bg-rose-500/20">
                          <Trash2 className="size-3" /> Clear Left
                        </button>
                      )}
                    </div>
                  </div>
                  <div className="flex gap-3 overflow-x-auto pb-1">
                    {sideSnapshots.length === 0 ? (
                      <div className="flex h-20 w-full items-center justify-center rounded-lg border border-dashed border-border text-sm text-muted-foreground">No left-side snapshots captured yet</div>
                    ) : (
                      sideSnapshots.map((item, index) => (
                        <div key={item.id} className="group relative aspect-square h-20 w-20 shrink-0 overflow-hidden rounded-lg border border-border bg-black">
                          <img src={item.preview} alt={`Left side snapshot ${index + 1}`} className="size-full object-contain bg-black" />
                          <div className="absolute left-1 bottom-1 rounded bg-black/60 px-1 py-0.5 text-[9px] font-mono text-white">Pass #{index + 1}</div>
                          <button type="button" onClick={() => removeSideSnapshot(item.id)} className="absolute right-1 top-1 flex size-5 items-center justify-center rounded-full bg-rose-600 text-white shadow transition-opacity hover:bg-rose-700" aria-label="Remove left side snapshot">
                            <XCircle className="size-3.5" />
                          </button>
                        </div>
                      ))
                    )}
                  </div>
                </div>

                {/* Row 3: CAM 3 Right Side View Snapshots */}
                <div className="rounded-xl border border-border bg-muted/20 px-4 py-3">
                  <div className="flex items-center justify-between gap-2 mb-2">
                    <span className="text-sm font-semibold text-foreground">CAM 3 (RIGHT SIDE)</span>
                    <div className="flex items-center gap-3">
                      <span className="text-xs text-muted-foreground">{rightSnapshots.length} / 2 passes</span>
                      {rightSnapshots.length > 0 && (
                        <button type="button" onClick={clearRightSnapshots} className="flex items-center gap-1 rounded-md border border-rose-500/30 bg-rose-500/10 px-2 py-0.5 text-xs font-medium text-rose-500 transition-colors hover:bg-rose-500/20">
                          <Trash2 className="size-3" /> Clear Right
                        </button>
                      )}
                    </div>
                  </div>
                  <div className="flex gap-3 overflow-x-auto pb-1">
                    {rightSnapshots.length === 0 ? (
                      <div className="flex h-20 w-full items-center justify-center rounded-lg border border-dashed border-border text-sm text-muted-foreground">No right-side snapshots captured yet</div>
                    ) : (
                      rightSnapshots.map((item, index) => (
                        <div key={item.id} className="group relative aspect-square h-20 w-20 shrink-0 overflow-hidden rounded-lg border border-border bg-black">
                          <img src={item.preview} alt={`Right side snapshot ${index + 1}`} className="size-full object-contain bg-black" />
                          <div className="absolute left-1 bottom-1 rounded bg-black/60 px-1 py-0.5 text-[9px] font-mono text-white">Pass #{index + 1}</div>
                          <button type="button" onClick={() => removeRightSnapshot(item.id)} className="absolute right-1 top-1 flex size-5 items-center justify-center rounded-full bg-rose-600 text-white shadow transition-opacity hover:bg-rose-700" aria-label="Remove right side snapshot">
                            <XCircle className="size-3.5" />
                          </button>
                        </div>
                      ))
                    )}
                  </div>
                </div>
              </div>
            </SectionCard>

            {/* ── Results panels ──────────────────────────────────────────── */}
            {/* ── Inspection Results & Verification View ────────────────── */}
            <AnimatePresence>
              {batchResult && (
                <motion.div
                  initial={{ opacity: 0, y: 12 }}
                  animate={{ opacity: 1, y: 0 }}
                  exit={{ opacity: 0 }}
                  className="space-y-6"
                >
                  {/* Single Clean Verdict Card */}
                  <div className={cn(
                    "rounded-2xl border-2 p-6 text-center shadow-lg transition-all",
                    batchResult.verdict === "ok" ? "border-emerald-500/60 bg-emerald-500/10" : "border-rose-500/60 bg-rose-500/10",
                  )}>
                    <div className="flex items-center justify-center gap-3">
                      {batchResult.verdict === "ok" ? (
                        <CheckCircle2 className="size-10 text-emerald-400" />
                      ) : (
                        <XCircle className="size-10 text-rose-400" />
                      )}
                      <h2 className={cn("text-2xl font-black tracking-tight",
                        batchResult.verdict === "ok" ? "text-emerald-300" : "text-rose-300"
                      )}>
                        {batchResult.verdict === "ok" ? "PART ACCEPTED" : "PART REJECTED"}
                      </h2>
                    </div>
                    <p className="mt-2 text-sm text-muted-foreground font-medium">
                      {batchResult.verdict === "ok"
                        ? "Part Verified — All dimensional parameters within tolerance • 0 surface defects detected across all captured frames"
                        : "Part Rejected — Dimensional measurement out of tolerance or surface defect detected"}
                    </p>
                  </div>

                  {/* Inspection Analysis Details */}
                  <SectionCard
                    title="Inspection Analysis & Annotated Verification"
                    subtitle={`Verified ${batchResult.total_pairs} captured pair(s) · ${batchResult.duration_ms}ms AI verification time`}
                  >
                    <div className="space-y-6">
                      {/* Dimensional Analysis Frames (Both Passes — Top + Left Side + Right Side Views) */}
                      {batchResult.annotated_frames.map((pair) => (
                        (pair.top_measure_b64 || pair.side_measure_b64 || pair.right_measure_b64) ? (
                          <div key={`dim-pass-${pair.pair_index}`} className="space-y-2 rounded-xl border border-brand-blue/30 bg-brand-blue/5 p-4">
                            <div className="flex items-center justify-between">
                              <h4 className="text-xs font-bold uppercase tracking-wider text-brand-blue flex items-center gap-1.5">
                                📐 Dimensional Measurement Model Analysis — Pass #{pair.pair_index}
                              </h4>
                              <span className="text-[11px] font-mono text-muted-foreground">Top + Left Side + Right Side Views</span>
                            </div>
                            <div className="grid gap-4 sm:grid-cols-3">
                              {pair.top_measure_b64 && (
                                <div className="space-y-1">
                                  <span className="text-[11px] font-mono text-muted-foreground">Pass #{pair.pair_index} Top — Dimensional Overlay</span>
                                  <img
                                    src={`data:image/jpeg;base64,${pair.top_measure_b64}`}
                                    alt={`Pass #${pair.pair_index} Top Measurement`}
                                    className="w-full rounded-md border border-border object-contain bg-black h-48"
                                  />
                                </div>
                              )}
                              {pair.side_measure_b64 && (
                                <div className="space-y-1">
                                  <span className="text-[11px] font-mono text-muted-foreground">Pass #{pair.pair_index} Left Side — Dimensional Overlay</span>
                                  <img
                                    src={`data:image/jpeg;base64,${pair.side_measure_b64}`}
                                    alt={`Pass #${pair.pair_index} Left Side Measurement`}
                                    className="w-full rounded-md border border-border object-contain bg-black h-48"
                                  />
                                </div>
                              )}
                              {pair.right_measure_b64 && (
                                <div className="space-y-1">
                                  <span className="text-[11px] font-mono text-muted-foreground">Pass #{pair.pair_index} Right Side — Dimensional Overlay</span>
                                  <img
                                    src={`data:image/jpeg;base64,${pair.right_measure_b64}`}
                                    alt={`Pass #${pair.pair_index} Right Side Measurement`}
                                    className="w-full rounded-md border border-border object-contain bg-black h-48"
                                  />
                                </div>
                              )}
                            </div>
                          </div>
                        ) : null
                      ))}

                      {/* Surface Defect Analysis Frames (All Captured Frames - filtered) */}
                      {(() => {
                        const surfaceInspectFrames = batchResult.annotated_frames.flatMap((pair) => {
                          const items = [];
                          if (pair.top_inspect_b64) {
                            items.push({
                              key: `p${pair.pair_index}-top-inspect`,
                              label: `Pair #${pair.pair_index} Top`,
                              b64: pair.top_inspect_b64,
                            });
                          }
                          if (pair.side_inspect_b64) {
                            items.push({
                              key: `p${pair.pair_index}-side-inspect`,
                              label: `Pair #${pair.pair_index} Left Side`,
                              b64: pair.side_inspect_b64,
                            });
                          }
                          if (pair.right_inspect_b64) {
                            items.push({
                              key: `p${pair.pair_index}-right-inspect`,
                              label: `Pair #${pair.pair_index} Right Side`,
                              b64: pair.right_inspect_b64,
                            });
                          }
                          return items;
                        });

                        return (
                          <div className="space-y-2 rounded-xl border border-border bg-card p-4">
                            <h4 className="text-xs font-bold uppercase tracking-wider text-rose-500 flex items-center gap-1.5">
                              🔍 Surface Defect Model Analysis ({surfaceInspectFrames.length} Frames — {batchResult.total_pairs} Pair{batchResult.total_pairs === 1 ? "" : "s"})
                            </h4>
                            <div className="grid gap-3 sm:grid-cols-3 md:grid-cols-3 lg:grid-cols-6">
                              {surfaceInspectFrames.map((item) => (
                                <div key={item.key} className="space-y-1 rounded-lg border border-border bg-muted/20 p-1.5">
                                  <div className="flex items-center justify-between text-[10px] font-mono text-muted-foreground">
                                    <span>{item.label}</span>
                                  </div>
                                  <img
                                    src={`data:image/jpeg;base64,${item.b64}`}
                                    alt={item.label}
                                    className="w-full rounded-md border border-border object-contain bg-black h-28"
                                  />
                                </div>
                              ))}
                            </div>
                          </div>
                        );
                      })()}

                      {/* Measurements Table & Defects List */}
                      <div className="grid gap-6 mt-6 lg:grid-cols-3">
                        {/* Measurements table */}
                        <div className="lg:col-span-2 space-y-2">
                          <h4 className="type-body-m font-bold text-foreground">
                            Measurement parameters ({batchResult.measurements.length} parameter{batchResult.measurements.length === 1 ? "" : "s"} evaluated)
                          </h4>
                          <div className="overflow-x-auto rounded-xl border border-border">
                            <table className="w-full">
                              <thead>
                                <tr className="border-b border-border bg-muted/40">
                                  <Th>Parameter</Th><Th>Measured</Th><Th>Expected</Th><Th>Tolerance</Th><Th>Status</Th>
                                </tr>
                              </thead>
                              <tbody className="divide-y divide-border">
                                {batchResult.measurements.map((m, idx) => (
                                  <tr key={`${m.parameter}-${m.pair_index ?? idx}`} className={m.pass ? "" : "bg-rose-500/5"}>
                                    <Td className="font-medium">
                                      {m.parameter}
                                    </Td>
                                    <Td className={cn("tabular font-semibold", m.pass ? "text-emerald-400" : "text-rose-400")}>
                                      {m.measured} {m.unit}
                                    </Td>
                                    <Td className="tabular text-muted-foreground">{m.expected} {m.unit}</Td>
                                    <Td className="tabular text-muted-foreground">±{m.tolerance} {m.unit}</Td>
                                    <Td>{m.pass ? <CheckCircle2 className="size-4 text-emerald-400" /> : <XCircle className="size-4 text-rose-400" />}</Td>
                                  </tr>
                                ))}
                              </tbody>
                            </table>
                          </div>
                        </div>

                        {/* Defects list */}
                        <div className="space-y-2">
                          <h4 className="type-body-m font-bold text-foreground">
                            Surface defect inspection ({batchResult.defects.length} defect{batchResult.defects.length === 1 ? "" : "s"} found)
                          </h4>
                          {batchResult.defects.length > 0 ? (
                            <ul className="space-y-2">
                              {batchResult.defects.map((d, i) => (
                                <li key={i} className="flex items-center justify-between gap-3 rounded-lg border border-rose-500/30 bg-rose-500/5 px-3 py-2">
                                  <div>
                                    <p className="type-body-m font-semibold text-rose-300 flex items-center gap-1.5">
                                      {d.pair_index ? <span className="rounded bg-rose-500/20 px-1.5 py-0.5 text-[10px] font-mono text-rose-200">Pair #{d.pair_index}</span> : null}
                                      {d.name}
                                    </p>
                                    <p className="type-caption text-muted-foreground">{d.cam} · Conf {(d.confidence * 100).toFixed(0)}%</p>
                                  </div>
                                  <AlertTriangle className="size-4 text-rose-400 shrink-0" />
                                </li>
                              ))}
                            </ul>
                          ) : (
                            <div className="flex h-32 items-center justify-center rounded-xl border border-dashed border-border bg-muted/20">
                              <p className="text-center type-body-s text-emerald-400 flex items-center gap-1.5 font-medium">
                                <CheckCircle2 className="size-4" /> No defects detected across captured frames
                              </p>
                            </div>
                          )}
                        </div>
                      </div>
                    </div>
                  </SectionCard>
                </motion.div>
              )}
            </AnimatePresence>

            {/* ── Inspection record ───────────────────────────────────────── */}
            <SectionCard title="Inspection record" subtitle="Context saved with this result">
              <div className="grid gap-4 sm:grid-cols-3">
                <div className="space-y-2">
                  <Label htmlFor="area">Area / line</Label>
                  <Input id="area" value={area} onChange={(e) => setArea(e.target.value)} />
                </div>
                <div className="space-y-2">
                  <Label htmlFor="shift">Shift</Label>
                  <Select value={shift} onValueChange={setShift}>
                    <SelectTrigger id="shift"><SelectValue /></SelectTrigger>
                    <SelectContent>
                      {["A", "B", "C"].map((s) => (
                        <SelectItem key={s} value={s}>Shift {s}</SelectItem>
                      ))}
                    </SelectContent>
                  </Select>
                </div>
                <div className="space-y-2">
                  <Label>Final verdict</Label>
                  <div className="flex h-9 items-center">
                    {finalStatus ? (
                      <StatusBadge status={finalStatus} />
                    ) : (
                      <span className="type-body-s text-muted-foreground">Perform snapshot inspect to get a verdict</span>
                    )}
                  </div>
                </div>
                <div className="space-y-2 sm:col-span-3">
                  <Label htmlFor="remarks">Remarks / Notes</Label>
                  <Textarea
                    id="remarks"
                    rows={2}
                    value={remarks}
                    onChange={(e) => setRemarks(e.target.value)}
                    placeholder="Operator notes, rework instructions, batch reference…"
                  />
                </div>
              </div>
            </SectionCard>
          </div>
        )}

        {/* Specifications Information Dialog */}
        <Dialog open={isSpecDialogOpen} onOpenChange={setIsSpecDialogOpen}>
          <DialogContent className="max-w-2xl max-h-[85vh] overflow-y-auto">
            <DialogHeader>
              <DialogTitle>Specifications: {activeSpecPart?.part_name}</DialogTitle>
              <DialogDescription>Reference standards and tolerance levels</DialogDescription>
            </DialogHeader>
            {activeSpecs.length === 0 ? (
              <p className="py-6 text-center type-body-m text-muted-foreground">
                No specification parameters defined for this part family.
              </p>
            ) : (
              <div className="mt-4 overflow-x-auto rounded-xl border border-border">
                <table className="w-full">
                  <thead>
                    <tr className="border-b border-border bg-muted/40">
                      <Th>Parameter</Th>
                      <Th>Expected</Th>
                      <Th>Tolerance</Th>
                      <Th>Unit</Th>
                      <Th>Notes</Th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-border">
                    {activeSpecs.map((s) => (
                      <tr key={s.id}>
                        <Td className="font-medium text-foreground">{s.parameter}</Td>
                        <Td className="tabular">{s.expected_value}</Td>
                        <Td className="tabular">{s.tolerance > 0 ? `±${s.tolerance}` : "—"}</Td>
                        <Td>{s.unit}</Td>
                        <Td className="text-muted-foreground">{s.notes || "—"}</Td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
          </DialogContent>
        </Dialog>

        <div className="flex items-center justify-between gap-3">
          <Button
            variant="outline"
            onClick={() => setStep((s) => Math.max(0, s - 1))}
            disabled={step === 0 || running !== null}
          >
            <ArrowLeft className="size-4" />
            Back
          </Button>

          {step === 0 ? null : (
            <Button onClick={handleSave} disabled={!finalStatus || running !== null}>
              {running === "save" ? (
                <Loader2 className="size-4 animate-spin" />
              ) : (
                <FileText className="size-4" />
              )}
              Save & generate report
            </Button>
          )}
        </div>
      </div>
    </AppShell>
  );
}

function Stepper({ step }: { step: number }) {
  return (
    <div className="surface-card flex flex-wrap items-center gap-3 p-4">
      {STEPS.map((s, i) => {
        const done = i < step;
        const active = i === step;
        return (
          <div key={s.label} className="flex flex-1 items-center gap-3">
            <motion.span
              animate={{ scale: active ? 1.05 : 1 }}
              className={cn(
                "flex size-9 shrink-0 items-center justify-center rounded-xl border",
                done && "border-success/30 bg-success/10 text-success",
                active && "border-primary bg-primary text-primary-foreground",
                !done && !active && "border-border bg-muted text-muted-foreground",
              )}
            >
              {done ? <Check className="size-4" /> : <s.icon className="size-4" />}
            </motion.span>
            <div className="min-w-0">
              <p className="type-caption text-muted-foreground">Step {i + 1}</p>
              <p
                className={cn(
                  "type-body-m truncate font-medium",
                  active ? "text-foreground" : "text-muted-foreground",
                )}
              >
                {s.label}
              </p>
            </div>
            {i < STEPS.length - 1 && (
              <span className="hidden h-px flex-1 bg-border sm:block" aria-hidden />
            )}
          </div>
        );
      })}
    </div>
  );
}

function Th({ children }: { children: React.ReactNode }) {
  return (
    <th className="px-4 py-2.5 text-left type-caption font-semibold uppercase tracking-wide text-muted-foreground">
      {children}
    </th>
  );
}

function Td({ children, className }: { children: React.ReactNode; className?: string }) {
  return <td className={cn("px-4 py-3 type-body-m", className)}>{children}</td>;
}

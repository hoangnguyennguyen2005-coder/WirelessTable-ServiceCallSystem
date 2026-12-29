import { useCallback, useEffect, useRef, useState } from "react";
import {
  api,
  detailSchema,
  isOverdue,
  message,
  useLive,
  useNow,
  type Detail,
  type ServiceRequest,
} from "./api";
import { DetailPanel } from "./DetailPanel";
import { HistoryPage } from "./HistoryPage";
import { Overview, type Filter } from "./Overview";
import { SettingsPage } from "./SettingsPage";
import { SimulatorPage } from "./SimulatorPage";
import { StaffDevicePage } from "./StaffDevicePage";

type Page = "overview" | "simulator" | "history" | "settings";

function NavIcon({ kind }: { kind: Page }) {
  if (kind === "overview")
    return (
      <svg
        width="18"
        height="18"
        viewBox="0 0 24 24"
        fill="none"
        stroke="currentColor"
        strokeWidth="2"
        strokeLinecap="round"
        strokeLinejoin="round"
        aria-hidden="true"
      >
        <path d="M3 10.5L12 3l9 7.5" />
        <path d="M5 9.5V19a1 1 0 0 0 1 1h12a1 1 0 0 0 1-1V9.5" />
        <path d="M9 20v-6h6v6" />
      </svg>
    );
  if (kind === "simulator")
    return (
      <svg
        width="18"
        height="18"
        viewBox="0 0 24 24"
        fill="none"
        stroke="currentColor"
        strokeWidth="2"
        strokeLinecap="round"
        strokeLinejoin="round"
        aria-hidden="true"
      >
        <circle cx="12" cy="12" r="9" />
        <circle cx="12" cy="12" r="3" />
      </svg>
    );
  if (kind === "history")
    return (
      <svg
        width="18"
        height="18"
        viewBox="0 0 24 24"
        fill="none"
        stroke="currentColor"
        strokeWidth="2"
        strokeLinecap="round"
        strokeLinejoin="round"
        aria-hidden="true"
      >
        <polyline points="22 12 18 12 15 21 9 3 6 12 2 12" />
      </svg>
    );
  return (
    <svg
      width="18"
      height="18"
      viewBox="0 0 24 24"
      fill="none"
      stroke="currentColor"
      strokeWidth="2"
      strokeLinecap="round"
      strokeLinejoin="round"
      aria-hidden="true"
    >
      <circle cx="12" cy="12" r="3" />
      <path d="M19.4 15a1.65 1.65 0 0 0 .33 1.82l.06.06a2 2 0 0 1-2.83 2.83l-.06-.06a1.65 1.65 0 0 0-1.82-.33 1.65 1.65 0 0 0-1 1.51V21a2 2 0 0 1-4 0v-.09A1.65 1.65 0 0 0 9 19.4a1.65 1.65 0 0 0-1.82.33l-.06.06a2 2 0 0 1-2.83-2.83l.06-.06A1.65 1.65 0 0 0 4.68 15a1.65 1.65 0 0 0-1.51-1H3a2 2 0 0 1 0-4h.09A1.65 1.65 0 0 0 4.6 9a1.65 1.65 0 0 0-.33-1.82l-.06-.06a2 2 0 0 1 2.83-2.83l.06.06A1.65 1.65 0 0 0 9 4.68a1.65 1.65 0 0 0 1-1.51V3a2 2 0 0 1 4 0v.09a1.65 1.65 0 0 0 1 1.51 1.65 1.65 0 0 0 1.82-.33l.06-.06a2 2 0 0 1 2.83 2.83l-.06.06A1.65 1.65 0 0 0 19.4 9a1.65 1.65 0 0 0 1.51 1H21a2 2 0 0 1 0 4h-.09a1.65 1.65 0 0 0-1.51 1z" />
    </svg>
  );
}

export default function App() {
  const { data, error, connected, refresh } = useLive();
  const [page, setPage] = useState<Page>("overview"),
    [selected, setSelected] = useState<number | null>(null),
    [detail, setDetail] = useState<Detail | null>(null),
    [detailError, setDetailError] = useState(""),
    [pending, setPending] = useState(false),
    [notice, setNotice] = useState(""),
    [filter, setFilter] = useState<Filter>("all"),
    [search, setSearch] = useState(""),
    [sound, setSound] = useState(false),
    [historyId, setHistoryId] = useState<string | null>(null);
  const now = useNow(data?.now);
  const simQueue = useRef<Promise<void>>(Promise.resolve());
  const audio = useRef<AudioContext | null>(null),
    seen = useRef<Set<string>>(new Set()),
    initialized = useRef(false);
  const staffPage = location.pathname === "/staff";
  const selectedRequest = data?.requests.find((r) => r.table_id === selected);
  const selectedRequestId = selectedRequest?.id,
    selectedVersion = selectedRequest?.version;
  const detailSequence = useRef(0);
  const detailId = historyId ?? selectedRequestId;
  const loadDetail = useCallback(async () => {
    const sequence = ++detailSequence.current;
    if (!detailId) {
      setDetail(null);
      return;
    }
    try {
      const value = detailSchema.parse(await api(`/requests/${detailId}`));
      if (sequence === detailSequence.current) {
        setDetail(value);
        setDetailError("");
      }
    } catch (e) {
      if (sequence === detailSequence.current) setDetailError(message(e));
    }
  }, [detailId]);
  useEffect(() => {
    void loadDetail();
    return () => {
      detailSequence.current++;
    };
  }, [loadDetail, selectedVersion, data?.now]);
  // Audible reminder once per new request and once when it becomes overdue (ER-F08).
  useEffect(() => {
    if (!data) return;
    const keys = data.requests.flatMap((r) => [
      r.id,
      ...(r.reminded_at ? [r.id + ":overdue"] : []),
    ]);
    if (
      initialized.current &&
      sound &&
      keys.some((k) => !seen.current.has(k)) &&
      audio.current
    ) {
      const oscillator = audio.current.createOscillator(),
        gain = audio.current.createGain();
      oscillator.frequency.value = 660;
      gain.gain.value = 0.08;
      oscillator.connect(gain);
      gain.connect(audio.current.destination);
      oscillator.start();
      oscillator.stop(audio.current.currentTime + 0.16);
    }
    keys.forEach((k) => seen.current.add(k));
    initialized.current = true;
  }, [data, sound]);
  useEffect(
    () => () => {
      void audio.current?.close();
    },
    [],
  );
  const run = async (path: string, body: unknown) => {
    if (pending) return;
    setPending(true);
    setNotice("");
    try {
      await api(path, body);
      await refresh();
    } catch (e) {
      setNotice(message(e));
      await refresh();
    } finally {
      setPending(false);
    }
  };
  const sim = (body: unknown) => {
    const task = simQueue.current.then(async () => {
      await api("/sim/action", body);
      await refresh();
    });
    simQueue.current = task.catch((e) => {
      setNotice(message(e));
    });
    return simQueue.current;
  };
  const action = (
    r: ServiceRequest,
    kind: string,
    extra: Record<string, unknown> = {},
  ) =>
    void run(`/requests/${r.id}/${kind}`, {
      expected_version: r.version,
      idempotency_key: crypto.randomUUID(),
      ...extra,
    });
  const close = () => {
    setSelected(null);
    setHistoryId(null);
    setDetail(null);
  };
  if (!data)
    return (
      <div className="canvas">
        <main className="initial">
          <div className="brand-mark">P4</div>
          <h1>PBL4 — Gọi phục vụ</h1>
          {error ? (
            <>
              <p role="alert">{error}</p>
              <button onClick={() => void refresh()}>Thử kết nối lại</button>
            </>
          ) : (
            <>
              <p>Đang kết nối trung tâm…</p>
              <div className="skeleton" />
              <div className="skeleton" />
            </>
          )}
        </main>
      </div>
    );
  const selectTable = (id: number) => {
    setHistoryId(null);
    setSelected(id);
    setDetail(null);
  };
  const toggleSound = () => {
    if (!audio.current) audio.current = new AudioContext();
    void audio.current.resume();
    setSound(!sound);
  };
  const overdue = data.requests.filter((r) => isOverdue(r, now, data.limits));
  const nav = (
    [
      ["overview", "Tổng quan"],
      ["simulator", "Bàn mô phỏng"],
      ["history", "Lịch sử"],
      ["settings", "Cấu hình"],
    ] as const
  ).filter(([key]) => key !== "simulator" || data.mode === "simulation");
  return (
    <div className={staffPage ? "canvas staff-canvas" : "canvas"}>
      <div className={staffPage ? "app staff-app" : "app"}>
        {!staffPage && (
          <aside className="sidebar">
            <a className="brand" href="/">
              <span className="brand-mark" aria-hidden="true">
                <svg
                  width="22"
                  height="22"
                  viewBox="0 0 24 24"
                  fill="none"
                  stroke="currentColor"
                  strokeWidth="2.5"
                  strokeLinecap="round"
                  strokeLinejoin="round"
                >
                  <path d="M13 2L4 14h7l-1 8 9-12h-7l1-8z" />
                </svg>
              </span>
              <span className="brand-label">
                PBL4<small>Gọi phục vụ</small>
              </span>
            </a>
            <nav className="nav-list" aria-label="Điều hướng chính">
              {nav.map(([key, label]) => (
                <button
                  key={key}
                  className={page === key ? "nav-item current" : "nav-item"}
                  onClick={() => {
                    setPage(key);
                    close();
                  }}
                >
                  <NavIcon kind={key} />
                  <span className="nav-text">{label}</span>
                  {page === key && (
                    <span className="nav-dot" aria-hidden="true" />
                  )}
                </button>
              ))}
            </nav>
            <div className="nav-bottom">
              {(data.mode === "simulation" || data.staff_stub) && (
                <a href="/staff" className="staff-pill">
                  <svg
                    width="15"
                    height="15"
                    viewBox="0 0 24 24"
                    fill="none"
                    stroke="currentColor"
                    strokeWidth="2.2"
                    strokeLinecap="round"
                    strokeLinejoin="round"
                    aria-hidden="true"
                  >
                    <path d="M18 13v6a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2V8a2 2 0 0 1 2-2h6" />
                    <polyline points="15 3 21 3 21 9" />
                    <line x1="10" y1="14" x2="21" y2="3" />
                  </svg>
                  <span>Thiết bị nhân viên</span>
                </a>
              )}
              <small className="nav-meta">
                Concept C ·{" "}
                {data.mode === "simulation" ? "Mô phỏng" : "Phần cứng"}
              </small>
            </div>
          </aside>
        )}
        <div className="workspace">
          <header className="topbar">
            {staffPage ? (
              <a className="staff-brand" href="/">
                <span className="brand-mark small" aria-hidden="true">
                  P4
                </span>
                <div>
                  <span className="eyebrow">WIRELESS TABLE-SERVICE</span>
                  <h1>PBL4 — Gọi phục vụ</h1>
                </div>
              </a>
            ) : (
              <div className="search-shell">
                <input
                  type="search"
                  className="search-pill"
                  aria-label="Tìm nhanh bàn"
                  placeholder="Tìm bàn hoặc số nút…"
                  value={search}
                  onChange={(e) => {
                    setSearch(e.target.value);
                    if (page !== "overview") setPage("overview");
                  }}
                />
                <svg
                  className="search-icon"
                  width="16"
                  height="16"
                  viewBox="0 0 24 24"
                  fill="none"
                  stroke="currentColor"
                  strokeWidth="2.2"
                  strokeLinecap="round"
                  strokeLinejoin="round"
                  aria-hidden="true"
                >
                  <circle cx="11" cy="11" r="7" />
                  <line x1="21" y1="21" x2="16.65" y2="16.65" />
                </svg>
              </div>
            )}
            <div className="top-capsule">
              <span className={`mode ${data.mode}`}>
                {data.mode === "simulation" ? "MÔ PHỎNG" : "PHẦN CỨNG"}
              </span>
              <span className="connection">
                <i className={connected ? "dot on" : "dot"} />
                <span className="connection-text">
                  {connected ? "Trung tâm trực tuyến" : "Đang kết nối lại"}
                </span>
              </span>
              <time>
                {new Date(now * 1000).toLocaleTimeString("vi-VN", {
                  timeZone: "Asia/Ho_Chi_Minh",
                  hour12: false,
                })}
              </time>
              <span className="venue-avatar" title={`Quán #${data.venue_id}`}>
                #{data.venue_id}
              </span>
            </div>
          </header>
          {(!connected || error) && (
            <div className="banner warning" role="status">
              Kết nối trung tâm bị gián đoạn. Đang kết nối lại và tải snapshot.{" "}
              {error}
              <button onClick={() => void refresh()}>Thử lại</button>
            </div>
          )}
          {!data.gateway.connected && (
            <div className="banner warning">
              Gateway đang ngắt · yêu cầu đã lưu vẫn được giữ, bàn sẽ đối soát
              khi liên lạc lại. {data.gateway.error}
            </div>
          )}
          {!staffPage && overdue.length > 0 && (
            <div className="banner reminder" role="status">
              ◷ Nhắc: {overdue.length} yêu cầu chưa hoàn tất sau 5 phút ·{" "}
              {overdue
                .map(
                  (r) =>
                    data.tables.find((t) => t.id === r.table_id)?.name ??
                    `Bàn ${r.table_id}`,
                )
                .join(", ")}
              <button
                onClick={() => {
                  setPage("overview");
                  setFilter("overdue");
                }}
              >
                Xem
              </button>
            </div>
          )}
          {notice && (
            <div className="banner danger" role="alert">
              {notice}
              <button onClick={() => setNotice("")}>Đóng</button>
            </div>
          )}
          {staffPage ? (
            <StaffDevicePage data={data} now={now} />
          ) : (
            <main className="page-enter" key={page}>
              {page === "overview" && (
                <Overview
                  data={data}
                  now={now}
                  filter={filter}
                  setFilter={setFilter}
                  search={search}
                  clearSearch={() => setSearch("")}
                  sound={sound}
                  toggleSound={toggleSound}
                  onSelect={selectTable}
                  onOpen={setPage}
                />
              )}
              {page === "simulator" && data.mode === "simulation" && (
                <SimulatorPage
                  data={data}
                  now={now}
                  pending={pending}
                  tableId={selected}
                  onTable={selectTable}
                  sim={sim}
                />
              )}
              {page === "history" && (
                <HistoryPage
                  data={data}
                  onDetail={(id) => {
                    setSelected(null);
                    setHistoryId(id);
                  }}
                />
              )}
              {page === "settings" && (
                <SettingsPage data={data} refresh={refresh} />
              )}
            </main>
          )}
          <footer className="app-footer">
            <span>
              TRUNG TÂM TẠI QUÁN ·{" "}
              {data.mode === "simulation"
                ? "DATABASE MÔ PHỎNG"
                : "DATABASE PHẦN CỨNG"}
            </span>
            <span>Tầm phủ RF / tuổi thọ pin thực tế: Chưa có dữ liệu đo</span>
          </footer>
        </div>
      </div>
      {((selected !== null && page !== "simulator") || historyId) &&
        !staffPage && (
          <DetailPanel
            data={data}
            now={now}
            table={data.tables.find((t) => t.id === selected)}
            detail={detail}
            detailId={detailId}
            error={detailError}
            pending={pending}
            onAction={action}
            onRetry={() => void loadDetail()}
            onClose={close}
            onSimulator={() => setPage("simulator")}
          />
        )}
    </div>
  );
}

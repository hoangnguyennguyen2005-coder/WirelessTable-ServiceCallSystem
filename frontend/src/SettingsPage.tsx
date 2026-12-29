import { useState, type ReactNode } from "react";
import { api, message, type Snapshot, type Staff, type Table } from "./api";

// Radio addresses the gateway firmware serves: table nodes 1..24.
const MAX_NODE = 24;
const LCD_LENGTH = 13;

/** Digits only, so an empty box stays empty instead of turning into 0. */
const digits = (text: string) => text.replace(/\D/g, "").replace(/^0+/, "");

/** Same rule as lcd_label() in the backend: the handheld font only has ASCII. */
const lcdText = (name: string) =>
  name
    .replace(/đ/g, "d")
    .replace(/Đ/g, "D")
    .normalize("NFD")
    .replace(/[^ -~]/g, "")
    .replace(/ +/g, " ")
    .trim();

const firstFree = (used: number[], max = 65535) => {
  for (let n = 1; n <= max; n++) if (!used.includes(n)) return n;
  return null;
};

type Result = { ok: boolean; text: string } | null;

/** Runs one save and keeps its outcome next to the form that asked for it. */
function useSave(refresh: () => Promise<void>) {
  const [busy, setBusy] = useState(false),
    [result, setResult] = useState<Result>(null);
  const save = async (path: string, body: unknown, done: string) => {
    setBusy(true);
    setResult(null);
    try {
      await api(path, body);
      setResult({ ok: true, text: done });
      return true;
    } catch (e) {
      setResult({ ok: false, text: message(e) });
      return false;
    } finally {
      await refresh();
      setBusy(false);
    }
  };
  return { busy, result, save, clear: () => setResult(null) };
}

function Outcome({ result }: { result: Result }) {
  if (!result) return null;
  return (
    <p
      className={result.ok ? "save-result ok" : "save-result failed"}
      role={result.ok ? "status" : "alert"}
    >
      {result.text}
    </p>
  );
}

function TableForm({
  table,
  tables,
  busy,
  onSave,
  onCancel,
  children,
}: {
  table: Table | null;
  tables: Table[];
  busy: boolean;
  onSave: (body: { node_id: number; name: string; enabled: boolean }) => void;
  onCancel: () => void;
  children: ReactNode;
}) {
  const free = firstFree(
    tables.map((t) => t.node_id),
    MAX_NODE,
  );
  const [node, setNode] = useState(String(table?.node_id ?? free ?? "")),
    // null: not typed yet, so the suggestion follows the node number.
    [typedName, setTypedName] = useState<string | null>(table?.name ?? null),
    [enabled, setEnabled] = useState(table ? Boolean(table.enabled) : true);
  const name = typedName ?? (node ? `Bàn ${node.padStart(2, "0")}` : "");
  const nodeId = Number(node);
  const owner = tables.find((t) => t.node_id === nodeId && t.id !== table?.id);
  const nodeError = !node
    ? null
    : nodeId > MAX_NODE
      ? `Gateway chỉ phục vụ số nút từ 1 đến ${MAX_NODE}.`
      : owner
        ? `Số nút ${node} đang dùng cho “${owner.name}”.`
        : null;
  const lcd = lcdText(name);
  const shown = lcd.slice(0, LCD_LENGTH).trim();
  const twin = tables.find(
    (t) =>
      t.id !== table?.id &&
      lcdText(t.name).slice(0, LCD_LENGTH).trim() === shown,
  );
  return (
    <form
      className="table-form"
      onSubmit={(e) => {
        e.preventDefault();
        if (!nodeError) onSave({ node_id: nodeId, name, enabled });
      }}
    >
      <h4>{table ? `Sửa “${table.name}”` : "Thêm bàn mới"}</h4>
      <label>
        Số nút bàn (node ID)
        <input
          inputMode="numeric"
          required
          value={node}
          aria-invalid={nodeError !== null}
          onChange={(e) => setNode(digits(e.target.value))}
        />
        <small className={nodeError ? "field-error" : undefined}>
          {nodeError ??
            (!table && free === null
              ? `Đã dùng hết ${MAX_NODE} số nút. Xoá một bàn để thêm bàn khác.`
              : "Phải trùng với số đã nạp trong mạch nút bàn, từ 1 đến 24.")}
        </small>
      </label>
      <label>
        Tên bàn
        <input
          required
          maxLength={80}
          value={name}
          onChange={(e) => setTypedName(e.target.value)}
        />
        <small>
          Màn hình thiết bị tay sẽ hiện:{" "}
          <output className="lcd-preview">{shown || "(số bàn)"}</output>
          {lcd.length > LCD_LENGTH &&
            ` Tên dài hơn ${LCD_LENGTH} ký tự nên bị cắt trên thiết bị tay.`}
        </small>
        {shown && twin && (
          <small className="field-error">
            Hiện giống hệt “{twin.name}” (nút số {twin.node_id}), nhân viên sẽ
            không phân biệt được. Nên đặt tên khác.
          </small>
        )}
      </label>
      <label className="check">
        <input
          type="checkbox"
          checked={enabled}
          onChange={(e) => setEnabled(e.target.checked)}
        />
        Bật sử dụng
      </label>
      {children}
      <div className="form-actions">
        <button className="primary" disabled={busy || nodeError !== null}>
          {table ? "Lưu thay đổi" : "Thêm bàn"}
        </button>
        <button type="button" disabled={busy} onClick={onCancel}>
          Huỷ
        </button>
      </div>
    </form>
  );
}

function TableSettings({
  data,
  refresh,
}: {
  data: Snapshot;
  refresh: () => Promise<void>;
}) {
  const { busy, result, save, clear } = useSave(refresh);
  // "new", or the id of the table being edited.
  const [editing, setEditing] = useState<number | "new" | null>(null),
    [removing, setRemoving] = useState<number | null>(null);
  const open = (target: number | "new" | null) => {
    clear();
    setRemoving(null);
    setEditing(target);
  };
  const form = (table: Table | null) => (
    <TableForm
      key={table?.id ?? "new"}
      table={table}
      tables={data.tables}
      busy={busy}
      onCancel={() => open(null)}
      onSave={(body) =>
        void save(
          "/config/tables",
          table ? { id: table.id, ...body } : body,
          table ? `Đã lưu “${body.name}”.` : `Đã thêm “${body.name}”.`,
        ).then((ok) => {
          if (ok) setEditing(null);
        })
      }
    >
      <Outcome result={result} />
    </TableForm>
  );
  return (
    <section className="settings-card">
      <div className="settings-card-heading">
        <h3>Bàn ({data.tables.length})</h3>
        <button
          className="primary"
          disabled={busy || editing === "new"}
          onClick={() => open("new")}
        >
          + Thêm bàn
        </button>
      </div>
      {editing === "new" && form(null)}
      {editing === null && <Outcome result={result} />}
      {!data.tables.length && editing !== "new" && (
        <p>Chưa có bàn nào. Bấm “Thêm bàn” để bắt đầu.</p>
      )}
      <ul className="config-list">
        {data.tables.map((t) => {
          if (editing === t.id) return <li key={t.id}>{form(t)}</li>;
          const active = data.requests.some((r) => r.table_id === t.id);
          return (
            <li key={t.id}>
              <div className="config-row">
                <div>
                  <strong>{t.name}</strong>
                  <small>
                    Nút số {t.node_id}
                    {!t.enabled && " · đang tắt"}
                    {active && " · đang có yêu cầu"}
                  </small>
                </div>
                <button
                  disabled={busy}
                  aria-label={`Sửa ${t.name}`}
                  onClick={() => open(t.id)}
                >
                  Sửa
                </button>
                <button
                  className="danger-text"
                  disabled={busy || active}
                  title={
                    active
                      ? "Hoàn tất yêu cầu của bàn trước khi xoá"
                      : undefined
                  }
                  aria-label={`Xoá ${t.name}`}
                  onClick={() => {
                    open(null);
                    setRemoving(t.id);
                  }}
                >
                  Xoá
                </button>
              </div>
              {removing === t.id && (
                <div className="confirm-remove">
                  <p>
                    Xoá “{t.name}” khỏi danh sách? Lịch sử cũ vẫn được giữ, nút
                    số {t.node_id} sẽ không gọi được nữa.
                  </p>
                  <button
                    className="danger-text"
                    disabled={busy}
                    onClick={() =>
                      void save(
                        `/config/tables/${t.id}/delete`,
                        {},
                        `Đã xoá “${t.name}”.`,
                      ).then(() => setRemoving(null))
                    }
                  >
                    Xoá bàn này
                  </button>
                  <button disabled={busy} onClick={() => setRemoving(null)}>
                    Giữ lại
                  </button>
                </div>
              )}
            </li>
          );
        })}
      </ul>
    </section>
  );
}

function StaffSettings({
  data,
  refresh,
}: {
  data: Snapshot;
  refresh: () => Promise<void>;
}) {
  const { busy, result, save, clear } = useSave(refresh);
  const [staff, setStaff] = useState<Staff | null>(data.staff[0] ?? null),
    [name, setName] = useState(staff?.name ?? ""),
    [deviceId, setDeviceId] = useState(String(staff?.device_id ?? "")),
    [active, setActive] = useState(staff ? Boolean(staff.active) : true),
    [available, setAvailable] = useState(
      staff ? Boolean(staff.available) : true,
    );
  const choose = (next: Staff | null) => {
    setStaff(next);
    setName(next?.name ?? "");
    setDeviceId(String(next?.device_id ?? ""));
    setActive(next ? Boolean(next.active) : true);
    setAvailable(next ? Boolean(next.available) : true);
  };
  return (
    <form
      onSubmit={(e) => {
        e.preventDefault();
        const body = {
          id: staff?.id ?? firstFree(data.staff.map((s) => s.id)),
          name,
          active,
          available,
          device_id: deviceId === "" ? null : Number(deviceId),
        };
        void save(
          "/config/staff",
          body,
          staff ? `Đã lưu “${name}”.` : `Đã thêm “${name}”.`,
        ).then((ok) => {
          if (ok && !staff) choose(null);
        });
      }}
    >
      <h3>Nhân viên và thiết bị</h3>
      <label>
        Đang chỉnh
        <select
          value={staff?.id ?? ""}
          onChange={(e) => {
            clear();
            choose(
              data.staff.find((s) => s.id === Number(e.target.value)) ?? null,
            );
          }}
        >
          {data.staff.map((s) => (
            <option key={s.id} value={s.id}>
              {s.name}
            </option>
          ))}
          <option value="">+ Nhân viên mới</option>
        </select>
      </label>
      <label>
        Tên
        <input
          required
          maxLength={80}
          value={name}
          onChange={(e) => setName(e.target.value)}
        />
      </label>
      <label>
        ID thiết bị nhân viên
        <input
          inputMode="numeric"
          value={deviceId}
          onChange={(e) => setDeviceId(digits(e.target.value))}
        />
        <small>
          Gateway phục vụ thiết bị tay 101 và 102. Để trống nếu chưa có thiết bị
          (khi đó không giao việc được).
        </small>
      </label>
      <label className="check">
        <input
          type="checkbox"
          checked={active}
          onChange={(e) => setActive(e.target.checked)}
        />
        Đang hoạt động
      </label>
      <label className="check">
        <input
          type="checkbox"
          checked={available}
          onChange={(e) => setAvailable(e.target.checked)}
        />
        Khả dụng để nhận việc
      </label>
      <Outcome result={result} />
      <button className="primary" disabled={busy}>
        {staff ? "Lưu nhân viên" : "Thêm nhân viên"}
      </button>
    </form>
  );
}

export function SettingsPage({
  data,
  refresh,
}: {
  data: Snapshot;
  refresh: () => Promise<void>;
}) {
  const limits = data.limits;
  return (
    <>
      <div className="section-heading">
        <div>
          <span className="eyebrow">THIẾT LẬP TẠI QUÁN</span>
          <h2>Bàn, nhân viên & thiết bị</h2>
          <p>
            Chỉ truy cập trên máy trung tâm (loopback). Chưa hỗ trợ LAN hoặc
            Internet.
          </p>
        </div>
      </div>
      <div className="settings-grid">
        <TableSettings data={data} refresh={refresh} />
        <StaffSettings data={data} refresh={refresh} />
        <section className="system-info">
          <h3>Thông số đang dùng</h3>
          <dl>
            <dt>Mã quán (venue)</dt>
            <dd>{data.venue_id}</dd>
            <dt>Giữ nút để gọi</dt>
            <dd>{limits.hold_seconds} giây</dd>
            <dt>Kết quả đăng ký tại bàn</dt>
            <dd>trong {limits.registration_seconds} giây</dd>
            <dt>Nhắc quản lý</dt>
            <dd>từ {limits.reminder_seconds} giây</dd>
            <dt>Ngưỡng chưa giải quyết</dt>
            <dd>{limits.unresolved_seconds} giây</dd>
            <dt>Chu kỳ liên lạc bàn / nhân viên</dt>
            <dd>
              {limits.poll_seconds} / {limits.staff_poll_seconds} giây
            </dd>
            <dt>Cửa sổ bấm đúp</dt>
            <dd>{data.double_ms} ms</dd>
            <dt>Lưu nhật ký sự kiện</dt>
            <dd>{limits.retention_days} ngày</dd>
          </dl>
          <small>
            Các mốc thời gian là giá trị đề xuất trong logbook, còn chờ thử với
            người dùng và firmware. Đổi bằng biến môi trường PBL_*.
          </small>
        </section>
      </div>
    </>
  );
}

import { useCallback, useEffect, useMemo, useState } from "react";
import { MdChevronRight, MdFolder, MdFolderOpen, MdPerson } from "react-icons/md";
import { getEdoStructure, startEdoSync, type EdoStructure } from "../../services/edoStructureService";
import type { AdminStrings } from "../../types/i18n";
import { buildEdoTree, filterEdo, type EdoTreeNode } from "../../utils/edoTree";
import styles from "./EdoStructureView.module.css";

interface EdoStructureViewProps {
  mounted: boolean;
  t: AdminStrings;
}

// Sinx bir necha daqiqa oladi — ishlayotganda holat shu oraliqda yangilanadi
const POLL_MS = 10_000;
// Navbatga qo'yilgan vazifa shu vaqtgacha boshlanmasa — kutish to'xtaydi
const QUEUE_WAIT_MS = 60_000;

function fmtDate(iso?: string | null): string {
  if (!iso) return "—";
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return "—";
  const pad = (n: number) => String(n).padStart(2, "0");
  return `${pad(d.getDate())}.${pad(d.getMonth() + 1)}.${d.getFullYear()} ${pad(d.getHours())}:${pad(d.getMinutes())}`;
}

interface BranchProps {
  node: EdoTreeNode;
  open: Set<string>;
  forceOpen: boolean;
  onToggle: (id: string) => void;
  admin: AdminStrings;
}

function Branch({ node, open, forceOpen, onToggle, admin }: BranchProps) {
  const hasChildren = node.children.length > 0 || node.employees.length > 0;
  const expanded = hasChildren && (forceOpen || open.has(node.edo_id));
  const label = (
    <>
      <span className={expanded ? `${styles.arrow} ${styles.arrowOpen}` : styles.arrow} aria-hidden="true">
        {hasChildren && <MdChevronRight />}
      </span>
      <span className={styles.folder} aria-hidden="true">{expanded ? <MdFolderOpen /> : <MdFolder />}</span>
      <span className={node.is_active ? styles.name : `${styles.name} ${styles.inactive}`}>{node.name}</span>
      {!node.is_active && <span className={styles.badge}>{admin.edoInactive}</span>}
    </>
  );
  return (
    <li>
      {hasChildren ? (
        <button type="button" className={styles.node} aria-expanded={expanded} onClick={() => onToggle(node.edo_id)}>
          {label}
        </button>
      ) : (
        <div className={styles.node}>{label}</div>
      )}
      {expanded && (
        <ul className={styles.list}>
          {node.employees.map((e) => (
            <li key={`p-${e.edo_id}`} className={styles.person}>
              <span className={styles.avatar} aria-hidden="true"><MdPerson /></span>
              <span className={e.is_active ? styles.personName : `${styles.personName} ${styles.inactive}`}>
                {e.full_name}
              </span>
              {/* Uzun lavozim "…" bilan kesiladi, to'lig'i — ustiga borganda */}
              {e.position && <span className={styles.position} title={e.position}>{e.position}</span>}
              {!e.is_active && <span className={styles.badge}>{admin.edoInactive}</span>}
            </li>
          ))}
          {node.children.map((c) => (
            <Branch key={c.edo_id} node={c} open={open} forceOpen={forceOpen} onToggle={onToggle} admin={admin} />
          ))}
        </ul>
      )}
    </li>
  );
}

export default function EdoStructureView({ mounted, t: admin }: EdoStructureViewProps) {
  const [data, setData] = useState<EdoStructure | null>(null);
  const [loading, setLoading] = useState(true);
  const [err, setErr] = useState<string | null>(null);
  const [queuedAt, setQueuedAt] = useState<number | null>(null);
  const [search, setSearch] = useState("");
  const [showInactive, setShowInactive] = useState(false);
  const [open, setOpen] = useState<Set<string>>(new Set());

  const load = useCallback(async () => {
    try {
      setData(await getEdoStructure());
      setErr(null);
    } catch (e) {
      setErr((e instanceof Error && e.message) || admin.edoLoadError);
    } finally {
      setLoading(false);
    }
  }, [admin.edoLoadError]);

  useEffect(() => {
    void load();
  }, [load]);

  // Vazifa boshlandi yoki tugadi — "navbatda" holati shart emas
  useEffect(() => {
    if (queuedAt === null || !data) return;
    const finished = data.last ? new Date(data.last.finished_at).getTime() >= queuedAt : false;
    if (data.running || finished) setQueuedAt(null);
  }, [data, queuedAt]);

  const busy = queuedAt !== null || !!data?.running;
  useEffect(() => {
    if (!busy) return;
    const id = window.setInterval(() => {
      if (queuedAt !== null && Date.now() - queuedAt > QUEUE_WAIT_MS) setQueuedAt(null);
      void load();
    }, POLL_MS);
    return () => window.clearInterval(id);
  }, [busy, queuedAt, load]);

  const runNow = async () => {
    try {
      await startEdoSync();
      setErr(null);
      setQueuedAt(Date.now());
    } catch (e) {
      setErr((e instanceof Error && e.message) || admin.edoLoadError);
    }
  };

  const items = useMemo(() => data?.items ?? [], [data]);
  const employees = useMemo(() => data?.employees ?? [], [data]);
  const visible = useMemo(() => {
    const shown = showInactive ? items : items.filter((i) => i.is_active);
    const people = showInactive ? employees : employees.filter((e) => e.is_active);
    const found = filterEdo(shown, people, search);
    return buildEdoTree(found.items, found.employees);
  }, [items, employees, search, showInactive]);
  const activeCount = items.filter((i) => i.is_active).length;
  // Bitta xodim bir necha bo'limda bo'lishi mumkin — odam bir marta sanaladi
  const peopleCount = useMemo(
    () => new Set(employees.filter((e) => e.is_active).map((e) => e.edo_id)).size,
    [employees],
  );

  const toggle = (id: string) =>
    setOpen((prev) => {
      const next = new Set(prev);
      if (!next.delete(id)) next.add(id);
      return next;
    });

  return (
    <div className={mounted ? `${styles.wrap} ${styles.in}` : styles.wrap}>
      <div className={styles.toolbar}>
        <p className={styles.hint}>{admin.edoHint}</p>
        <button
          type="button"
          className={styles.runBtn}
          onClick={() => void runNow()}
          disabled={busy || !data?.configured}
        >
          {busy ? admin.edoRunning : admin.edoRun}
        </button>
      </div>

      {err && <div className={styles.error} role="alert">{err}</div>}
      {data && !data.configured && <div className={styles.info}>{admin.edoNotConfigured}</div>}
      {data?.last && !data.last.ok && (
        <div className={styles.error} role="alert">
          {admin.edoLastFailed(fmtDate(data.last.finished_at))} {data.last.error}
        </div>
      )}

      {data && (
        <div className={styles.facts}>
          <span>{admin.edoLastSync}: <b>{fmtDate(data.last_synced_at)}</b></span>
          <span>{admin.edoActive}: <b>{activeCount}</b></span>
          <span>{admin.edoInactive}: <b>{items.length - activeCount}</b></span>
          {data.last?.ok && (
            <span>{admin.edoReport(data.last.created, data.last.updated, data.last.deactivated)}</span>
          )}
          <span>{admin.edoEmployees}: <b>{peopleCount}</b></span>
          {data.last?.ok && (
            <span>
              {admin.edoReport(
                data.last.employees_created,
                data.last.employees_updated,
                data.last.employees_deactivated,
              )}
            </span>
          )}
        </div>
      )}

      <div className={styles.filters}>
        <input
          type="search"
          className={styles.search}
          value={search}
          onChange={(e) => setSearch(e.target.value)}
          placeholder={admin.edoSearch}
          aria-label={admin.edoSearch}
        />
        <label className={styles.check}>
          <input type="checkbox" checked={showInactive} onChange={(e) => setShowInactive(e.target.checked)} />
          {admin.edoShowInactive}
        </label>
      </div>

      <div className={styles.tree}>
        {!loading && visible.length === 0 && <div className={styles.empty}>{admin.edoEmpty}</div>}
        <ul className={`${styles.list} ${styles.rootList}`}>
          {visible.map((n) => (
            <Branch
              key={n.edo_id}
              node={n}
              open={open}
              forceOpen={search.trim() !== ""}
              onToggle={toggle}
              admin={admin}
            />
          ))}
        </ul>
      </div>
    </div>
  );
}

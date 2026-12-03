import { useEffect, useMemo, useState } from "react";
import {
  Area,
  CartesianGrid,
  ComposedChart,
  Line,
  ReferenceLine,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from "recharts";
import { api } from "../api";
import { shortHour } from "../lib/format";
import { CHART } from "../lib/palette";
import type { LiveStationCard as Card, LiveLabel } from "../types";
import { CloseIcon } from "./icons";
import styles from "./LiveStationCard.module.css";
import { Badge, SectionLabel, Skeleton } from "./ui";

const CHIP: Record<LiveLabel, string> = {
  "Will run out": styles.runOut ?? "",
  "Will fill up": styles.fillUp ?? "",
  "Has spare": styles.spare ?? "",
  "Leave alone": styles.alone ?? "",
};

/** Minutes after midnight of the card's day, read straight from the ISO string (all times are New York time). */
function minutesOf(iso: string, day: string): number {
  const m = Number(iso.slice(11, 13)) * 60 + Number(iso.slice(14, 16)) + Number(iso.slice(17, 19) || 0) / 60;
  return iso.slice(0, 10) > day ? m + 1440 : m;
}

function clock(min: number): string {
  const h = Math.floor(min / 60) % 24;
  const mm = Math.round(min % 60);
  const hh = h % 12 === 0 ? 12 : h % 12;
  return `${hh}:${String(mm).padStart(2, "0")} ${h < 12 ? "am" : "pm"}`;
}

interface Props {
  id: string;
  dark: boolean;
  version: number; // bumps when the live state refreshes, so the card refreshes with it
  onClose: () => void;
}

export function LiveStationCard({ id, dark, version, onClose }: Props) {
  const [card, setCard] = useState<Card | null>(null);
  const [error, setError] = useState<string | null>(null);
  const c = CHART[dark ? "dark" : "light"];

  useEffect(() => {
    let alive = true;
    api.liveStation(id).then(
      (d) => {
        if (alive) {
          setCard(d);
          setError(null);
        }
      },
      (e: Error) => alive && setError(e.message),
    );
    return () => {
      alive = false;
    };
  }, [id, version]);

  const data = useMemo(() => {
    if (!card) return [];
    const day = card.as_of.slice(0, 10);
    const rows: { x: number; mean?: number; band?: [number, number]; actual?: number }[] = [];
    for (const a of card.actual_today) rows.push({ x: minutesOf(a.t, day), actual: a.bikes });
    const s = card.series;
    if (s) s.times.forEach((t, i) => rows.push({ x: minutesOf(t, day), mean: s.mean[i], band: [s.p10[i] ?? 0, s.p90[i] ?? 0] }));
    return rows.sort((a, b) => a.x - b.x);
  }, [card]);

  if (error) return <aside className={styles.sheet}>{error}</aside>;
  if (!card) {
    return (
      <aside className={styles.sheet} aria-busy="true">
        <Skeleton height={28} width="70%" />
        <Skeleton height={64} />
        <Skeleton height={220} />
      </aside>
    );
  }

  const n = card.now;
  const p = card.projection;
  const day = card.as_of.slice(0, 10);
  const nowMin = minutesOf(card.as_of, day);
  const notes = card.checks.filter((k) => k.severity === "warn");
  const skipped = card.checks.filter((k) => k.severity === "block");

  return (
    <aside className={styles.sheet} aria-label={`Station ${card.name}`}>
      <header className={styles.header}>
        <div>
          <h2 className={styles.title}>{card.name}</h2>
          <div className={styles.meta}>
            {card.role && <Badge tone="dark">{card.role}</Badge>}
            <span>As of {card.as_of_label}</span>
          </div>
        </div>
        <button type="button" className={styles.close} onClick={onClose} aria-label="Close station details">
          <CloseIcon size={18} />
        </button>
      </header>

      <section className={styles.block}>
        <SectionLabel>Right now</SectionLabel>
        <div className={styles.stats}>
          <div>
            <div className={styles.big}>{n.bikes}</div>
            <div className={styles.statLabel}>bikes{n.ebikes ? ` (${n.ebikes} e-bikes)` : ""}</div>
          </div>
          <div>
            <div className={styles.big}>{n.docks_free}</div>
            <div className={styles.statLabel}>free docks</div>
          </div>
          <div>
            <div className={styles.big}>{n.out_of_service}</div>
            <div className={styles.statLabel}>out of service</div>
          </div>
        </div>
        <div className={styles.statLabel}>
          of {n.capacity} docks · {n.bikes_disabled} broken bikes, {n.docks_disabled} broken docks
        </div>
      </section>

      <section className={styles.block}>
        <SectionLabel>Today&apos;s pace</SectionLabel>
        <p className={styles.line}>{card.pace.label}</p>
      </section>

      <section className={styles.block}>
        <div className={`${styles.chip} ${CHIP[card.label]}`}>{card.chip}</div>
        <p className={styles.line}>{card.reason}</p>
      </section>

      {card.series && p ? (
        <section className={styles.block}>
          <SectionLabel>Rest of today</SectionLabel>
          <div className={styles.chart}>
            <ResponsiveContainer width="100%" height={220}>
              <ComposedChart data={data} margin={{ top: 14, right: 12, bottom: 0, left: -14 }}>
                <CartesianGrid stroke={c.grid} vertical={false} />
                <XAxis
                  type="number"
                  dataKey="x"
                  domain={[0, 1440]}
                  ticks={[0, 360, 720, 1080, 1440]}
                  tickFormatter={(m: number) => shortHour(m / 60)}
                  stroke={c.ink2}
                  tickLine={false}
                  axisLine={{ stroke: c.grid }}
                  fontSize={12}
                />
                <YAxis domain={[0, n.usable_slots]} allowDecimals={false} stroke={c.ink2} tickLine={false} axisLine={false} fontSize={12} width={40} />
                <ReferenceLine y={0} stroke={c.ink2} strokeDasharray="4 3" label={{ value: "empty", position: "insideBottomRight", fill: c.ink2, fontSize: 11 }} />
                <ReferenceLine y={n.usable_slots} stroke={c.ink2} strokeDasharray="4 3" label={{ value: "full", position: "insideTopRight", fill: c.ink2, fontSize: 11 }} />
                <ReferenceLine x={nowMin} stroke={c.ink} label={{ value: "now", position: "insideTopLeft", fill: c.ink, fontSize: 11 }} />
                <Area dataKey="band" stroke="none" fill={c.accent} fillOpacity={0.16} isAnimationActive={false} connectNulls />
                <Line dataKey="mean" name="Expected" stroke={c.accent} strokeWidth={2} dot={false} isAnimationActive={false} connectNulls />
                <Line dataKey="actual" name="Actual so far" stroke={c.ink} strokeWidth={1.5} dot={false} isAnimationActive={false} connectNulls />
                <Tooltip
                  labelFormatter={(m) => clock(Number(m))}
                  formatter={(v, name) => [Array.isArray(v) ? `${Math.round(Number(v[0]))} to ${Math.round(Number(v[1]))}` : Math.round(Number(v)), name === "band" ? "10-90% range" : name]}
                  contentStyle={{ background: c.surface, border: `1px solid ${c.grid}`, borderRadius: 8, fontSize: 13 }}
                  labelStyle={{ color: c.ink }}
                  itemStyle={{ color: c.ink }}
                />
              </ComposedChart>
            </ResponsiveContainer>
          </div>
          <p className={styles.footnote}>
            Shaded band: 10th to 90th percentile of 200 simulated days. Forecast: {card.forecast_source} × today&apos;s pace. Expected{" "}
            {Math.round(p.expected_end)} bikes at midnight.
          </p>
        </section>
      ) : (
        <p className={styles.line}>No projection: this station is skipped.</p>
      )}

      {(notes.length > 0 || skipped.length > 0) && (
        <section className={styles.block}>
          <SectionLabel>Data check</SectionLabel>
          <ul className={styles.checks}>
            {skipped.map((k) => (
              <li key={k.code}>
                <strong>Skipped:</strong> {k.message}
              </li>
            ))}
            {notes.map((k) => (
              <li key={k.code}>{k.message}</li>
            ))}
          </ul>
        </section>
      )}
    </aside>
  );
}

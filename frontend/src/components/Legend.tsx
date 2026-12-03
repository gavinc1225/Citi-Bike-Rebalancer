import styles from "./Legend.module.css";

export type LegendItem = { label: string; tone: "surplus" | "deficit" | "balanced" | "spare" };

export function Legend({ title, streets, items }: { title: string; streets: boolean | null; items: LegendItem[] }) {
  return (
    <div className={styles.legend} aria-label="Map legend">
      <span className={styles.title}>{title}</span>
      {items.map((it) => (
        <span className={styles.item} key={it.label}>
          <span className={`${styles.dot} ${styles[it.tone]}`} /> {it.label}
        </span>
      ))}
      {streets === false && <span className={styles.note}>Street paths unavailable · straight lines</span>}
    </div>
  );
}

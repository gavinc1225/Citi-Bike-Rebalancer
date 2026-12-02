import styles from "./Legend.module.css";

export function Legend({
  title,
  streets,
  labels = ["Surplus", "Deficit", "Balanced"],
}: {
  title: string;
  streets: boolean | null;
  labels?: [string, string, string];
}) {
  return (
    <div className={styles.legend} aria-label="Map legend">
      <span className={styles.title}>{title}</span>
      <span className={styles.item}>
        <span className={`${styles.dot} ${styles.surplus}`} /> {labels[0]}
      </span>
      <span className={styles.item}>
        <span className={`${styles.dot} ${styles.deficit}`} /> {labels[1]}
      </span>
      <span className={styles.item}>
        <span className={`${styles.dot} ${styles.balanced}`} /> {labels[2]}
      </span>
      {streets === false && <span className={styles.note}>Street paths unavailable · straight lines</span>}
    </div>
  );
}

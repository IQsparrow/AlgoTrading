/** A screen that is planned but not built yet. */
export function Placeholder({ title, text }: { title: string; text: string }) {
  return (
    <div className="placeholder">
      <h2>{title}</h2>
      <p className="muted">Coming soon</p>
      <p className="muted small">{text}</p>
    </div>
  );
}

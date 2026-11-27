import { useId } from "react";

interface Item { id: string; label: string; disabled?: boolean }
interface Props { label: string; items: Item[]; value: string; onChange: (id: string) => void }

export function Tabs({ label, items, value, onChange }: Props) {
  const prefix = useId();
  return <div className="ui-tabs" role="tablist" aria-label={label}>
    {items.map((item) => <button key={item.id} id={`${prefix}-${item.id}`} role="tab" type="button"
      disabled={item.disabled} aria-selected={item.id === value} tabIndex={item.id === value ? 0 : -1}
      onClick={() => onChange(item.id)} onKeyDown={(event) => {
        if (!["ArrowLeft", "ArrowRight", "Home", "End"].includes(event.key)) return;
        event.preventDefault();
        const enabled = items.filter((entry) => !entry.disabled);
        const index = enabled.findIndex((entry) => entry.id === item.id);
        const next = event.key === "Home" ? enabled[0] : event.key === "End" ? enabled[enabled.length - 1]
          : enabled[(index + (event.key === "ArrowRight" ? 1 : enabled.length - 1)) % enabled.length];
        if (next) { onChange(next.id); document.getElementById(`${prefix}-${next.id}`)?.focus(); }
      }}>{item.label}</button>)}
  </div>;
}
import { Button } from "./Button";
import { ModalSurface } from "./ModalSurface";

interface Props {
  open: boolean; title: string; consequence: string; confirmLabel?: string;
  onConfirm: () => void; onClose: () => void; destructive?: boolean; busy?: boolean;
}

export function ConfirmDialog({ open, title, consequence, confirmLabel = "Confirm", onConfirm,
  onClose, destructive = true, busy }: Props) {
  return <ModalSurface open={open} title={title} onClose={() => { if (!busy) onClose(); }}>
    <p>{consequence}</p>
    <div className="ui-dialog-actions">
      <Button onClick={onClose} disabled={busy}>Cancel</Button>
      <Button variant={destructive ? "danger" : "primary"} busy={busy} onClick={onConfirm}>
        {confirmLabel}</Button>
    </div>
  </ModalSurface>;
}
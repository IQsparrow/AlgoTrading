import { X } from "lucide-react";
import type { ReactNode } from "react";
import { Button } from "./Button";
import { ModalSurface } from "./ModalSurface";

interface Props { open: boolean; title: string; onClose: () => void; children: ReactNode }

export function Drawer({ open, title, onClose, children }: Props) {
  return <ModalSurface open={open} title={title} onClose={onClose} drawer>
    <Button variant="ghost" className="ui-drawer-close" onClick={onClose}
      aria-label="Close drawer" title="Close drawer"><X size={20} aria-hidden="true" /></Button>
    <div className="ui-drawer-content">{children}</div>
  </ModalSurface>;
}
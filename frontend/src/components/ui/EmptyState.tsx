import { Inbox } from "lucide-react";
import type { ReactNode } from "react";
import { Button } from "./Button";

interface Props { message: string; icon?: ReactNode; action?: { label: string; onClick: () => void } }

export function EmptyState({ message, icon, action }: Props) {
  return <div className="ui-empty" role="status">
    <span aria-hidden="true">{icon ?? <Inbox size={24} />}</span>
    <p>{message}</p>
    {action && <Button variant="primary" onClick={action.onClick}>{action.label}</Button>}
  </div>;
}
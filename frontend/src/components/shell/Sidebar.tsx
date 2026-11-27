import { groupedNav, type ViewId } from "../../lib/nav";
import { NavIcon } from "./NavIcon";

interface Props {
  view: ViewId;
  role: string | null;
  folded: boolean;
  /** Under 768 px the sidebar is a drawer; this says whether it is open. */
  drawerOpen: boolean;
  onSelect: (view: ViewId) => void;
  onToggleFold: () => void;
  onCloseDrawer: () => void;
}

/** Left navigation: Trade, Build, Run, System. Folds to icons; a drawer on phones. */
export function Sidebar({ view, role, folded, drawerOpen, onSelect, onToggleFold, onCloseDrawer }: Props) {
  return (
    <>
      {drawerOpen && <div className="sidebar-scrim" onClick={onCloseDrawer} aria-hidden="true" />}
      <aside
        className={`sidebar${folded ? " folded" : ""}${drawerOpen ? " drawer-open" : ""}`}
        aria-label="Main"
      >
        <div className="sidebar-brand">
          <span className="logo-mark" aria-hidden="true" />
          <span className="nav-label brand-name">Algo Platform</span>
        </div>
        <nav>
          {groupedNav(role).map((entry) => (
            <div key={entry.group} className="nav-group">
              <div className="caption nav-label">{entry.label}</div>
              {entry.items.map((item) => (
                <button
                  key={item.id}
                  type="button"
                  className={`nav-item${item.id === view ? " active" : ""}`}
                  aria-current={item.id === view ? "page" : undefined}
                  title={item.label}
                  onClick={() => onSelect(item.id)}
                >
                  <NavIcon name={item.id} />
                  <span className="nav-label">{item.label}</span>
                </button>
              ))}
            </div>
          ))}
        </nav>
        <button
          type="button"
          className="nav-item sidebar-fold"
          onClick={onToggleFold}
          aria-label={folded ? "Expand sidebar" : "Collapse sidebar"}
          title={folded ? "Expand sidebar" : "Collapse sidebar"}
        >
          <NavIcon name={folded ? "unfold" : "fold"} />
          <span className="nav-label">Collapse</span>
        </button>
      </aside>
    </>
  );
}

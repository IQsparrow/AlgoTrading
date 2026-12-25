import type { AuthUser } from "../../api/auth";
import { connectionTabsFor, placeOf, tabsFor, type MarketId, type Place, type ViewId } from "../../lib/nav";
import { AccountScreen } from "../AccountScreen";
import { AiSettings } from "../AiSettings";
import { AlertsPanel } from "../AlertsPanel";
import { Connections } from "../Connections";
import { MarketCalendar } from "../MarketCalendar";
import { Mt5Screen } from "../Mt5Screen";
import { RatesScreen } from "../RatesScreen";
import { UsersScreen } from "../UsersScreen";
import { TelegramSection } from "../telegram/TelegramSection";
import { Tabs } from "../ui/Tabs";
import { RiskSettings } from "./RiskSettings";

interface Props {
  place: Place;
  market: MarketId;
  role: string | null;
  user: AuthUser | null;
  onPlace: (place: Place) => void;
  onOpen: (view: ViewId) => void;
  onRatesChanged: () => void;
  onCalendarSaved: () => void;
}

/** The Settings of one market (#/<market>/settings/<section>): India never shows MT5, Forex never
 * shows Flattrade, Indian charges or the NSE calendar. Users and Account are the same in both. */
export function SettingsScreen({ place, market, role, user, onPlace, onOpen, onRatesChanged, onCalendarSaved }: Props) {
  const sections = tabsFor(market, "settings", role);
  const go = (tab: string, sub = "") => onPlace(placeOf(market, "settings", tab, sub));
  return (
    <div className="settings">
      <h1 className="page-title">{market === "india" ? "India settings" : "Forex settings"}</h1>
      <Tabs label="Settings sections" items={sections.map((s) => ({ id: s.id, label: s.label }))} value={place.tab} onChange={(id) => go(id)} />
      <div className="settings-body">
        {place.tab === "connections" && (
          <>
            <Tabs label="Connections" items={connectionTabsFor(market).map((t) => ({ id: t.id, label: t.label }))} value={place.sub} onChange={(id) => go("connections", id)} />
            {place.sub === "flattrade" && <Connections role={role} />}
            {place.sub === "mt5" && <Mt5Screen />}
            {place.sub === "telegram" && <TelegramSection onShowSignals={() => onOpen("signals")} />}
            {place.sub === "ai" && <AiSettings />}
          </>
        )}
        {place.tab === "risk" && <RiskSettings userId={user?.id ?? null} market={market} />}
        {place.tab === "charges" && <RatesScreen role={role} onChanged={onRatesChanged} />}
        {place.tab === "alerts" && (
          <div className="paper">
            <AlertsPanel role={role} />
            {market === "india" && <MarketCalendar role={role} onSaved={onCalendarSaved} />}
          </div>
        )}
        {place.tab === "users" && <UsersScreen role={role} meId={user?.id ?? null} />}
        {place.tab === "account" && <AccountScreen user={user} />}
      </div>
    </div>
  );
}
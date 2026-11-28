import { useState } from "react";
import type { ViewId } from "../lib/nav";
import { SignalsScreen } from "./SignalsScreen";
import { TelegramSection } from "./telegram/TelegramSection";
import { Tabs } from "./ui/Tabs";

const TABS = [{ id: "send", label: "Send signals" }, { id: "telegram", label: "Telegram" }];

/** Signals: send them by hand or by webhook, or let a Telegram chat send them. */
export function SignalsPage({ onOpen }: { onOpen?: (view: ViewId) => void }) {
  const [tab, setTab] = useState("send");
  return (
    <div className="signals-tabs">
      <Tabs label="Signal sources" items={TABS} value={tab} onChange={setTab} />
      {tab === "send" ? <SignalsScreen onOpen={onOpen} /> : <TelegramSection onShowSignals={() => setTab("send")} />}
    </div>
  );
}

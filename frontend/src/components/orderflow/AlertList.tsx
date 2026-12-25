import type { RaisedAlert } from "../../api/orderflowStrategy";
import { istClock, istDay } from "../../lib/orderflow";
import { DataTable } from "../ui/DataTable";
import { InlineNote } from "../ui/InlineNote";

const DELIVERY = { sent: "Sent", held_back: "Not sent, too soon after the last one", no_channel: "Only listed here" } as const;

/** Where alerts go, and the latest ones. */
export function AlertList({ label, channels, limit, raised }: { label: string; channels: string[]; limit: string; raised: RaisedAlert[] }) {
  return (
    <>
      {channels.length === 0
        ? <InlineNote text="No message channel is set up on this server, so alerts are only listed here. Telegram or email can be set up on the server." />
        : <p className="ui-field-hint">Sent to {channels.join(" and ")}, {limit}.</p>}
      <div className="of-scroll">
        <DataTable label={label} dense rows={raised} rowKey={(r) => `${r.at}${r.title}`} emptyMessage="No alert yet since the server started." columns={[
          { key: "at", label: "Time (IST)", render: (r) => `${istDay(r.at)}, ${istClock(r.at, true)}` },
          { key: "title", label: "Alert", render: (r) => <><b>{r.title}</b><br />{r.body}</> },
          { key: "delivery", label: "Message", render: (r) => DELIVERY[r.delivery] },
        ]} />
      </div>
    </>
  );
}

import { type FormEvent, useState } from "react";
import { errorMessage } from "../../api/client";
import { correctNewsEvent, createNewsEvent, type Importance, type NewsEvent, type NewsEventDetail, type NewsFields } from "../../api/news";
import { CATEGORY_OPTIONS, emptyFields, fieldsOf, fromIstParts, IMPORTANCE_OPTIONS, STATUS_OPTIONS, toIstParts } from "../../lib/news";
import { Button } from "../ui/Button";
import { FormField } from "../ui/FormField";
import { InlineNote } from "../ui/InlineNote";
import { SelectField } from "../ui/SelectField";
import { TextAreaField } from "../ui/TextAreaField";

/** Add an event, or correct one: a correction is a new version and the old one is kept. */
export function NewsForm({ event, onSaved }: { event: NewsEvent | null; onSaved: (saved: NewsEventDetail) => void }) {
  const [clientRef] = useState(() => `${Date.now().toString(36)}-${Math.random().toString(36).slice(2, 12)}`);
  const [fields, setFields] = useState<NewsFields>(() => (event ? fieldsOf(event) : emptyFields()));
  const [scheduled, setScheduled] = useState(() => toIstParts(event?.scheduled_at ?? null));
  const [happened, setHappened] = useState(() => toIstParts(event?.occurred_at ?? null));
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const set = <K extends keyof NewsFields>(name: K, value: NewsFields[K]) => setFields((now) => ({ ...now, [name]: value }));
  const value = (text: string) => (text.trim() === "" ? null : text.trim());

  async function save(submit: FormEvent) {
    submit.preventDefault();
    const body: NewsFields = {
      ...fields,
      scheduled_at: fromIstParts(scheduled.date, scheduled.time, event?.scheduled_at ?? null),
      occurred_at: fromIstParts(happened.date, happened.time, event?.occurred_at ?? null),
    };
    if (body.title.trim() === "") return setError("Give the event a title.");
    if (body.scheduled_at === null && body.occurred_at === null) return setError("Give the date it is scheduled for, or the date it happened.");
    setBusy(true);
    setError("");
    try {
      onSaved(event ? await correctNewsEvent(event.id, body) : await createNewsEvent(clientRef, body));
    } catch (err) {
      setError(errorMessage(err));
    } finally {
      setBusy(false);
    }
  }

  return (
    <form className="news-form" aria-label={event ? "Correct event" : "New event"} onSubmit={(e) => void save(e)}>
      <FormField label="Title" value={fields.title} maxLength={200} onValueChange={(v) => set("title", v)} />
      <div className="news-pair">
        <SelectField label="Category" value={fields.category} options={CATEGORY_OPTIONS} onValueChange={(v) => set("category", v)} />
        <SelectField label="Importance" value={fields.importance} options={IMPORTANCE_OPTIONS} onValueChange={(v) => set("importance", v as Importance)} />
        <FormField label="Scheduled date" type="date" value={scheduled.date} onValueChange={(v) => setScheduled((now) => ({ ...now, date: v }))} />
        <FormField label="Scheduled time" hint="IST" type="time" value={scheduled.time} onValueChange={(v) => setScheduled((now) => ({ ...now, time: v }))} />
        <FormField label="Happened on" type="date" value={happened.date} onValueChange={(v) => setHappened((now) => ({ ...now, date: v }))} />
        <FormField label="Happened at" hint="IST" type="time" value={happened.time} onValueChange={(v) => setHappened((now) => ({ ...now, time: v }))} />
        <SelectField label="Status" value={fields.status} options={STATUS_OPTIONS} onValueChange={(v) => set("status", v)} />
        <FormField label="Unit" hint="Optional" value={fields.unit} maxLength={16} onValueChange={(v) => set("unit", v)} />
        <FormField label="Country" placeholder="US, IN" value={fields.country} maxLength={2} onValueChange={(v) => set("country", v.toUpperCase())} />
        <FormField label="Currency" placeholder="USD, INR" value={fields.currency} maxLength={3} onValueChange={(v) => set("currency", v.toUpperCase())} />
        <FormField label="Actual" inputMode="decimal" value={fields.actual ?? ""} onValueChange={(v) => set("actual", value(v))} />
        <FormField label="Expected" inputMode="decimal" value={fields.consensus ?? ""} onValueChange={(v) => set("consensus", value(v))} />
        <FormField label="Previous" inputMode="decimal" value={fields.previous ?? ""} onValueChange={(v) => set("previous", value(v))} />
        <FormField label="Source" hint="Optional" value={fields.source_name} maxLength={80} onValueChange={(v) => set("source_name", v)} />
      </div>
      <FormField label="Source link" hint="Optional" type="url" value={fields.source_url} maxLength={500} onValueChange={(v) => set("source_url", v)} />
      <TextAreaField label="Notes" value={fields.summary} maxLength={2000} onValueChange={(v) => set("summary", v)} />
      {error !== "" && <InlineNote tone="danger" text={error} />}
      <Button type="submit" variant="primary" busy={busy} busyLabel="Saving...">{event ? "Save correction" : "Add event"}</Button>
    </form>
  );
}

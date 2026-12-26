import { useId, useRef, useState } from "react";
import { addWord, removeWord } from "../../lib/telegram";
import { Button } from "../ui/Button";

interface Props {
  label: string;
  hint: string;
  words: string[];
  onChange: (next: string[]) => void;
  disabled?: boolean;
}

/** A list of words or phrases: type one and press Add or Enter, or just move on; remove with the × on each. */
export function WordListField({ label, hint, words, onChange, disabled }: Props) {
  const id = useId();
  const [draft, setDraft] = useState("");
  const [error, setError] = useState<string | null>(null);

  // Leaving the box adds what was typed, so a word is never lost for want of pressing Add.
  const addedOnLeave = useRef(false);

  function add() {
    if (addedOnLeave.current && draft.trim() === "") { // the Add press that took focus away: already added
      addedOnLeave.current = false;
      return;
    }
    addedOnLeave.current = false;
    const result = addWord(words, draft);
    setError(result.error);
    if (result.error === null) {
      onChange(result.list);
      setDraft("");
    }
  }

  return (
    <div className="ui-field tg-words">
      <label htmlFor={id}>{label}</label>
      <div className="tg-words-entry">
        <input id={id} type="text" value={draft} disabled={disabled} maxLength={80} aria-invalid={error !== null}
          aria-describedby={`${id}-hint${error !== null ? ` ${id}-error` : ""}`}
          onChange={(event) => { setDraft(event.target.value); setError(null); addedOnLeave.current = false; }}
          onBlur={() => { if (draft.trim() !== "") { add(); addedOnLeave.current = true; } }}
          onKeyDown={(event) => { if (event.key === "Enter") { event.preventDefault(); add(); } }} />
        <Button onClick={add} disabled={disabled} aria-label={`Add to ${label}`}>Add</Button>
      </div>
      <span id={`${id}-hint`} className="ui-field-hint">{hint}</span>
      {error !== null && <span id={`${id}-error`} className="ui-field-error" role="alert">{error}</span>}
      {words.length > 0 && (
        <ul className="tg-chips" aria-label={`${label} list`}>
          {words.map((word) => (
            <li key={word} className="tg-chip">
              <span>{word}</span>
              <button type="button" disabled={disabled} aria-label={`Remove ${word} from ${label}`} onClick={() => onChange(removeWord(words, word))}>×</button>
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}

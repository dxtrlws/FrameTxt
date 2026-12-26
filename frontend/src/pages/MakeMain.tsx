import { useId, useState, type FormEvent, type ReactNode } from "react";
import { api, ApiError, type MainPlan, type MediaServerRow } from "../api";
import { ServerLogo } from "../ServerLogo";
import { Button, cx, Dialog } from "../ui";
import { listed, plural } from "./SettingsServers";
import { ConfirmPassword, refusal, type Refusal } from "./SignIn";

/** Make another server the main one: what happens to the cards, the password, and when the numbers changed meanwhile,
 * the new ones to agree to. */
export function MakeMain({
  server,
  plan: first,
  main,
  others,
  onDone,
  onClose,
}: {
  server: MediaServerRow;
  plan: MainPlan;
  main: MediaServerRow;
  /** The servers besides these two. */
  others: MediaServerRow[];
  onDone: () => Promise<void>;
  onClose: () => void;
}) {
  const id = useId();
  const [plan, setPlan] = useState(first);
  const [password, setPassword] = useState("");
  const [wrong, setWrong] = useState<Refusal | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  const submit = async (e: FormEvent) => {
    e.preventDefault();
    if (busy) return;
    setBusy(true);
    setWrong(null);
    setError(null);
    const { missing: _missing, fewer: _fewer, ...agreed } = plan;
    try {
      await api.post(`/api/servers/${server.id}/main`, { password, agreed });
    } catch (err) {
      const why = refusal(err, "Couldn't change the main server.");
      if (err instanceof ApiError && err.plan) setPlan(err.plan);
      if (why.wrongPassword) setWrong(why);
      else setError(why.text);
      setBusy(false);
      return;
    }
    await onDone();
  };

  const waiting = [main, ...others].map((s) => s.name);
  return (
    <Dialog
      title={`Make ${server.name} your main server?`}
      icon={<ServerLogo kind={server.kind} />}
      onClose={onClose}
      busy={busy}
      buttons={
        <>
          <Button type="button" onClick={onClose} disabled={busy}>
            Cancel
          </Button>
          <Button type="submit" form={id} variant={plan.deleted ? "danger" : "primary"} busy={busy} disabled={!password}>
            {plan.deleted ? `Make main and delete ${plural(plan.deleted, "card")}` : "Make main"}
          </Button>
        </>
      }
    >
      <p className="text-[15px] leading-[22px]">
        FrameTxt will read its library from {server.name}. {main.name} stays connected as one of your other servers.
      </p>
      <ul className="flex flex-col gap-3">
        <Point tone="bg-approved" title={plan.kept ? `${plural(plan.kept, "card")} ${plan.kept === 1 ? "is" : "are"} kept.` : "Nothing needs keeping."}>
          {keptText(plan, server.name)}
        </Point>
        {plan.deleted > 0 && (
          <Point tone="bg-failed" title={`${plural(plan.deleted, "card")} ${plan.deleted === 1 ? "is" : "are"} deleted from FrameTxt.`}>
            {plan.missing.length > 0 && `${server.name} doesn't have ${some(plan.missing)}, or has it in a library that gets no cards. `}
            {plan.fewer.length > 0 && `${server.name} has fewer episodes or copies of ${some(plan.fewer)}. `}
            To get {main.name}'s own pictures back, restore the originals on {plan.missing.length + plan.fewer.length === 1 ? "that show" : "those shows"} first.
            {Math.max(plan.missing.length, plan.fewer.length) > NAMED && <AllShows names={[...plan.missing, ...plan.fewer]} />}
          </Point>
        )}
        {plan.left > 0 && (
          <Point tone="bg-muted">
            {plural(plan.left, "card")} in libraries on {server.name} that get no cards any more {plan.left === 1 ? "stays" : "stay"} there. FrameTxt can't restore{" "}
            {plan.left === 1 ? "it" : "them"} afterwards.
          </Point>
        )}
        <Point tone="bg-muted">
          Afterwards, check the library {waiting.length === 1 ? "mapping" : "mappings"} of {listed(waiting)}. {waiting.length === 1 ? "It gets" : "They get"} no cards
          until you do.
        </Point>
      </ul>
      <form id={id} onSubmit={submit} className="flex flex-col gap-3">
        <ConfirmPassword
          id={`${id}-password`}
          value={password}
          onChange={(v) => {
            setWrong(null);
            setPassword(v);
          }}
          error={wrong}
          autoFocus
        />
        {error && (
          <p role="alert" className="text-sm text-failed">
            {error}
          </p>
        )}
      </form>
    </Dialog>
  );
}

function keptText({ kept, there, to_send }: MainPlan, name: string): string {
  if (!there && !to_send) return "";
  if (!there) return to_send === kept ? `${kept === 1 ? "It needs" : "They all need"} sending to ${name}.` : `${to_send} ${to_send === 1 ? "needs" : "need"} sending to ${name}.`;
  const sent = there === kept ? `${kept === 1 ? "It's" : "They're all"} already on ${name} and ${kept === 1 ? "stays" : "stay"} sent.` : `${there} ${there === 1 ? "is" : "are"} already on ${name} and ${there === 1 ? "stays" : "stay"} sent.`;
  if (!to_send) return sent;
  return `${sent} ${there + to_send === kept ? `The other ${to_send}` : to_send} ${to_send === 1 ? "needs" : "need"} sending.`;
}

const NAMED = 8;

/** "Harbor Lights or Copper Canyon", or the first few "or 12 other shows". */
function some(names: string[]): string {
  return listed(names.length > NAMED ? [...names.slice(0, NAMED), plural(names.length - NAMED, "other show")] : names, "or");
}

function AllShows({ names }: { names: string[] }) {
  return (
    <details className="mt-2">
      <summary className="cursor-pointer font-semibold text-text">See all {names.length} shows</summary>
      <ul tabIndex={0} aria-label="Shows whose cards are deleted" className="mt-2 max-h-40 overflow-y-auto rounded-lg border border-line bg-raised px-3 py-2">
        {names.map((name, i) => (
          <li key={i}>{name}</li>
        ))}
      </ul>
    </details>
  );
}

function Point({ tone, title, children }: { tone: string; title?: string; children: ReactNode }) {
  return (
    <li className="flex gap-3 text-sm leading-[21px] text-muted">
      <span aria-hidden className={cx("mt-[7px] h-[7px] w-[7px] shrink-0 rounded-full", tone)} />
      <span>
        {title && <b className="font-semibold text-text">{title}</b>} {children}
      </span>
    </li>
  );
}

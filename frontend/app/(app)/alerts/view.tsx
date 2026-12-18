"use client";
import { useState } from "react";
import { useSearchParams } from "next/navigation";
import { BellRing, CheckCheck, Plus, Send, Trash2 } from "lucide-react";
import { useApp } from "@/components/rw/app-context";
import { Badge, Button, Dialog, Empty, Field, Load, PageHeader, Panel, Tabs, Toggle, inputCls } from "@/components/rw/ui";
import { api } from "@/lib/api";
import { fmtDate } from "@/lib/format";
import { Linkified } from "@/components/rw/signals";
import { PrioritiesEditor, TOPIC_LABEL } from "@/components/rw/priorities";
import type { Alert, AlertRule, Channel, FeedbackReason, Topic } from "@/lib/types";
import { useResource } from "@/lib/use-resource";
import { cn } from "@/lib/utils";

const KIND_LABEL: Record<AlertRule["kind"], string> = { pricing_change: "Any pricing change", high_move: "High-significance move", competitor: "Anything from a competitor", external_event: "External event (funding, leadership…)" };
const CH_LABEL: Record<Channel, string> = { in_app: "In-app", telegram: "Telegram", email: "Email" };
const REASON_LABEL: Record<FeedbackReason, string> = { not_my_market: "Not my market", cosmetic: "Cosmetic change", duplicate: "Duplicate", inaccurate: "Inaccurate", already_known: "Already knew", other: "Other" };
const PART_LABEL = { severity: "Severity", relevance: "Relevance to your priorities", trust: "Source trust", confidence: "Detection confidence", novelty: "New (not seen in 14 days)" } as const;
const DELIVERY_LABEL = { immediate: "pushed now", digest: "in digest", inbox: "inbox only" } as const;

function WhyAlert({ a }: { a: Alert }) {
  const p = a.score_parts;
  if (!p || a.score === null) return null;
  return (
    <details className="mt-1.5 text-xs">
      <summary className="cursor-pointer text-ink-muted hover:text-ink">Why this alert · score {a.score.toFixed(2)}{a.delivery ? ` · ${DELIVERY_LABEL[a.delivery]}` : ""}</summary>
      <dl className="mt-1.5 grid max-w-md grid-cols-[1fr_auto_auto] gap-x-3 gap-y-0.5 font-mono text-2xs text-ink-muted">
        {(Object.keys(PART_LABEL) as (keyof typeof PART_LABEL)[]).map((k) => (
          <div key={k} className="contents"><dt className="font-sans text-xs">{PART_LABEL[k]}</dt><dd className="tabular-nums">{p[k].toFixed(2)}</dd><dd className="tabular-nums text-ink-faint">×{p.weights[k]}</dd></div>
        ))}
        <div className="contents"><dt className="font-sans text-xs">Your feedback on {TOPIC_LABEL[p.topic as Topic] ?? p.topic}</dt><dd className="tabular-nums">×{p.feedback.toFixed(2)}</dd><dd className="text-ink-faint">{p.feedback_counts.relevant}↑ {p.feedback_counts.not_relevant}↓</dd></div>
      </dl>
      <p className="mt-1 text-ink-faint">Severity: {p.severity_label}. Topic weight {p.topic_weight}{p.competitor_weight !== 1 ? `, competitor weight ${p.competitor_weight}` : ""}{p.keyword_hits.length ? `, matched: ${p.keyword_hits.join(", ")}` : ""}.</p>
    </details>
  );
}

function Feedback({ a, onDone }: { a: Alert; onDone: () => void }) {
  const { toast } = useApp();
  const [open, setOpen] = useState(false);
  const [reason, setReason] = useState<FeedbackReason>("not_my_market");
  const send = async (relevant: boolean) => {
    const r = await api.alertFeedback(a.id, relevant ? { relevant } : { relevant, reason });
    if (!r.ok) { toast(r.error, "error"); return; }
    setOpen(false); onDone();
    toast(relevant ? "Thanks. Similar alerts will rank higher." : "Thanks. Similar alerts from this competitor will rank lower.");
  };
  if (!open) return <div className="flex gap-1"><Button size="sm" variant="ghost" onClick={() => send(true)}>Relevant</Button><Button size="sm" variant="ghost" onClick={() => setOpen(true)}>Not relevant</Button></div>;
  return (
    <div className="flex items-center gap-1.5">
      <label className="sr-only" htmlFor={`why-${a.id}`}>Why is it not relevant?</label>
      <select id={`why-${a.id}`} className={`${inputCls} h-8 w-40`} value={reason} onChange={(e) => setReason(e.target.value as FeedbackReason)}>
        {(Object.keys(REASON_LABEL) as FeedbackReason[]).map((k) => <option key={k} value={k}>{REASON_LABEL[k]}</option>)}
      </select>
      <Button size="sm" onClick={() => send(false)}>Send</Button>
      <Button size="sm" variant="ghost" onClick={() => setOpen(false)}>Cancel</Button>
    </div>
  );
}

function NewRule({ open, onClose, onDone }: { open: boolean; onClose: () => void; onDone: () => void }) {
  const { companies, toast } = useApp();
  const [name, setName] = useState("");
  const [kind, setKind] = useState<AlertRule["kind"]>("pricing_change");
  const [company, setCompany] = useState<number | "">("");
  const [channels, setChannels] = useState<Channel[]>(["in_app"]);
  const [err, setErr] = useState<string | null>(null);
  const submit = async (e: React.FormEvent) => {
    e.preventDefault();
    const r = await api.createRule({ name: name.trim() || KIND_LABEL[kind], kind, company_id: company === "" ? null : company, channels, enabled: true });
    if (!r.ok) { setErr(r.error); return; }
    toast("Rule created"); onDone(); onClose(); setName(""); setErr(null);
  };
  return (
    <Dialog open={open} onClose={onClose} title="New alert rule">
      <form onSubmit={submit} className="space-y-4">
        <Field label="Trigger">{(id) => <select id={id} className={inputCls} value={kind} onChange={(e) => setKind(e.target.value as AlertRule["kind"])}>{Object.entries(KIND_LABEL).map(([k, v]) => <option key={k} value={k}>{v}</option>)}</select>}</Field>
        <Field label="Company" hint={kind === "competitor" ? "Required for this trigger" : "Optional: limit the rule to one company"}>{(id) => (
          <select id={id} className={inputCls} value={company} onChange={(e) => setCompany(e.target.value ? Number(e.target.value) : "")} required={kind === "competitor"}>
            <option value="">Any company</option>{companies.map((c) => <option key={c.id} value={c.id}>{c.name}</option>)}
          </select>
        )}</Field>
        <Field label="Name">{(id) => <input id={id} className={inputCls} value={name} onChange={(e) => setName(e.target.value)} placeholder={KIND_LABEL[kind]} maxLength={200} />}</Field>
        <fieldset>
          <legend className="mb-1.5 text-sm font-medium">Deliver to</legend>
          <div className="flex flex-wrap gap-4">
            {(["in_app", "telegram", "email"] as Channel[]).map((c) => (
              <label key={c} className="flex items-center gap-2 text-sm">
                <input type="checkbox" className="size-4 accent-[var(--rw-signal)]" checked={channels.includes(c)} disabled={c === "in_app"}
                  onChange={(e) => setChannels((x) => (e.target.checked ? [...x, c] : x.filter((y) => y !== c)))} />{CH_LABEL[c]}
              </label>
            ))}
          </div>
        </fieldset>
        {err ? <p role="alert" className="text-sm text-removed">{err}</p> : null}
        <div className="flex justify-end gap-2"><Button onClick={onClose}>Cancel</Button><Button type="submit" variant="primary">Create rule</Button></div>
      </form>
    </Dialog>
  );
}

export default function AlertsView() {
  const { epoch, toast, companyName, reloadAlerts, unreadCount } = useApp();
  const [tab, setTab] = useState<"inbox" | "rules">(useSearchParams().get("tab") === "rules" ? "rules" : "inbox");
  const [unreadOnly, setUnreadOnly] = useState(false);
  const alerts = useResource(() => api.alerts(unreadOnly), [epoch, unreadOnly]);
  const rules = useResource(() => api.alertRules(), [epoch]);
  const [adding, setAdding] = useState(false);
  const [testing, setTesting] = useState<string | null>(null);

  const read = async (id: number) => {
    const r = await api.readAlert(id);
    if (r.ok && alerts.state === "ok") { alerts.setData((xs) => xs.map((a) => (a.id === id ? r.data : a))); reloadAlerts(); }
  };
  const readAll = async () => {
    const r = await api.readAllAlerts();
    if (!r.ok) { toast(r.error, "error"); return; }
    alerts.reload(); reloadAlerts(); toast(`${r.data.updated} alert(s) marked read`);
  };
  const clearRead = async () => {
    if (!confirm("Delete all alerts you have already read? Unread alerts are kept.")) return;
    const r = await api.clearReadAlerts();
    if (!r.ok) { toast(r.error, "error"); return; }
    alerts.reload(); reloadAlerts(); toast(`${r.data.deleted} read alert(s) cleared`);
  };
  const test = async (c: "telegram" | "email") => {
    setTesting(c);
    const r = await api.testAlert(c);
    setTesting(null);
    if (!r.ok) toast(r.error, "error");
    else toast(`${CH_LABEL[c]}: ${r.data.result.replace(/^not_configured:\s*/, "Not set up yet. ").replace(/_/g, " ")}`, r.data.result === "sent" ? "ok" : r.data.result.startsWith("skipped") ? "info" : "error");
  };
  const sendDigest = async () => {
    const r = await api.sendDigest();
    if (!r.ok) toast(r.error, "error");
    else toast(r.data.sent ? `Digest sent with ${r.data.sent} alert(s)` : "Nothing is waiting for the digest", r.data.sent ? "ok" : "info");
  };
  const patchRule = async (id: number, b: Partial<AlertRule>) => {
    const r = await api.updateRule(id, b);
    if (r.ok && rules.state === "ok") rules.setData((x) => ({ ...x, rules: x.rules.map((y) => (y.id === id ? r.data : y)) }));
    else if (!r.ok) toast(r.error, "error");
  };
  const delRule = async (id: number) => {
    const r = await api.deleteRule(id);
    if (r.ok) rules.reload(); else toast(r.error, "error");
  };

  return (
    <div>
      <PageHeader code="Act · alerts" title="Alerts" lead="Rules decide which changes, moves and events are eligible; each one gets an explainable score, and only high scores are pushed now. The rest wait for your digest. Your feedback tunes the ranking."
        actions={tab === "inbox" ? <><Button onClick={readAll}><CheckCheck /> Mark all read</Button><Button onClick={clearRead}><Trash2 /> Clear read</Button></> : <Button variant="primary" onClick={() => setAdding(true)}><Plus /> New rule</Button>} />
      <Tabs label="Alerts" value={tab} onChange={setTab} tabs={[{ key: "inbox", label: "Inbox", count: unreadCount }, { key: "rules", label: "Rules & channels" }]} />
      <div className="mt-5" role="tabpanel">
        {tab === "inbox" ? (
          <>
            <label className="mb-4 flex items-center gap-2 text-sm text-ink-muted"><Toggle checked={unreadOnly} onChange={setUnreadOnly} label="Unread only" /> Unread only</label>
            <Load r={alerts} rows={5} empty={(xs) => xs.length ? null : <Empty title="No alerts">Alerts appear when a rule matches a new change, move or external event.</Empty>}>
              {(xs) => (
                <ul className="divide-y divide-line rounded-lg border border-line bg-surface">
                  {xs.map((a) => (
                    <li key={a.id} className={cn("flex gap-3 px-4 py-3", !a.read && "bg-evidence/5")}>
                      <BellRing className={cn("mt-0.5 size-4 shrink-0", a.read ? "text-ink-faint" : "text-evidence")} aria-hidden />
                      <div className="min-w-0 flex-1">
                        <p className={cn("text-sm", !a.read && "font-medium")}>{a.title}</p>
                        <p className="mt-0.5 text-xs text-ink-muted"><Linkified text={a.body} /></p>
                        <p className="mt-1 flex flex-wrap gap-2 font-mono text-2xs text-ink-faint">
                          <span>{fmtDate(a.created_at, true)}</span><span>{a.ref_type} #{a.ref_id}</span>{a.company_id ? <span>{companyName(a.company_id)}</span> : null}
                          {Object.entries(a.deliveries).map(([c, s]) => <span key={c}>{CH_LABEL[c as Channel] ?? c}: {s.replace(/^not_configured.*/, "not set up").replace(/_/g, " ")}</span>)}
                        </p>
                        <WhyAlert a={a} />
                      </div>
                      <div className="flex shrink-0 flex-col items-end gap-1">
                        {a.score !== null ? <Badge tone={a.delivery === "immediate" ? "signal" : "neutral"}>{a.score.toFixed(2)}</Badge> : null}
                        {!a.read ? <Button size="sm" variant="ghost" onClick={() => read(a.id)}>Mark read</Button> : null}
                        <Feedback a={a} onDone={() => { alerts.reload(); reloadAlerts(); }} />
                      </div>
                    </li>
                  ))}
                </ul>
              )}
            </Load>
          </>
        ) : (
          <Load r={rules} rows={4}>
            {(d) => (
              <div className="grid gap-6 xl:grid-cols-[minmax(0,1fr)_360px]">
                <Panel title="Rules">
                  {d.rules.length ? (
                    <ul className="divide-y divide-line">
                      {d.rules.map((r) => (
                        <li key={r.id} className="flex flex-wrap items-center gap-3 py-3">
                          <Toggle checked={r.enabled} onChange={(v) => patchRule(r.id, { enabled: v })} label={`Enable ${r.name}`} />
                          <div className="min-w-0 flex-1">
                            <p className="text-sm font-medium">{r.name}</p>
                            <p className="text-xs text-ink-muted">{KIND_LABEL[r.kind]}{r.company_id ? ` · ${companyName(r.company_id)}` : ""}</p>
                          </div>
                          <div className="flex gap-1.5">
                            {(["in_app", "telegram", "email"] as Channel[]).map((c) => {
                              const on = r.channels.includes(c);
                              return (
                                <button key={c} type="button" aria-pressed={on} disabled={c === "in_app"}
                                  onClick={() => patchRule(r.id, { channels: on ? r.channels.filter((x) => x !== c) : [...r.channels, c] })}
                                  className={cn("rounded-sm border px-1.5 py-0.5 font-mono text-2xs uppercase", on ? "border-signal/50 text-signal" : "border-line-strong text-ink-faint")}>{CH_LABEL[c]}</button>
                              );
                            })}
                          </div>
                          <button type="button" aria-label={`Delete ${r.name}`} onClick={() => delRule(r.id)} className="text-ink-faint hover:text-removed"><Trash2 className="size-4" /></button>
                        </li>
                      ))}
                    </ul>
                  ) : <Empty title="No rules" action={<Button variant="primary" onClick={() => setAdding(true)}><Plus /> New rule</Button>}>A rule decides which changes, moves or events raise an alert. Add one to start receiving alerts.</Empty>}
                </Panel>
                <Panel title="Channels">
                  <ul className="space-y-4">
                    {(Object.keys(d.channels) as Channel[]).map((c) => (
                      <li key={c}>
                        <div className="flex items-center gap-2">
                          <span className="text-sm font-medium">{CH_LABEL[c]}</span>
                          <Badge tone={d.channels[c].enabled ? "signal" : "evidence"}>{d.channels[c].enabled ? "configured" : "setup needed"}</Badge>
                          {c === "in_app"
                            ? <Button size="sm" className="ml-auto" onClick={() => toast("In-app: delivered. Matching alerts appear in this inbox and the bell.", "ok")}><Send /> Send test</Button>
                            : <Button size="sm" className="ml-auto" busy={testing === c} disabled={!d.channels[c].enabled} title={d.channels[c].enabled ? undefined : `Set up ${CH_LABEL[c]} first (see the steps below)`} onClick={() => test(c as "telegram" | "email")}><Send /> Send test</Button>}
                        </div>
                        {d.channels[c].hint ? <p className="mt-1 text-xs text-ink-muted">{d.channels[c].hint} <span className="block font-mono text-2xs text-ink-faint">Set it in <code>.env</code> and restart the backend. Keys are never stored in the UI.</span></p> : null}
                        {c === "telegram" && !d.channels[c].enabled ? <ol className="mt-1.5 list-decimal pl-5 text-xs text-ink-muted"><li>Create a bot with @BotFather and copy its token.</li><li>Message the bot, then read your chat id from getUpdates.</li><li>Set TELEGRAM_BOT_TOKEN and TELEGRAM_CHAT_ID.</li></ol> : null}
                        {c === "email" && !d.channels[c].enabled ? <p className="mt-1 text-xs text-ink-muted">Needs SMTP_HOST, SMTP_PORT, SMTP_USER, SMTP_PASSWORD, SMTP_FROM, SMTP_TO.</p> : null}
                      </li>
                    ))}
                  </ul>
                </Panel>
                <Panel title="Priorities & delivery" className="xl:col-span-2" actions={<Button size="sm" onClick={sendDigest}><Send /> Send digest now</Button>}>
                  <PrioritiesEditor />
                </Panel>
              </div>
            )}
          </Load>
        )}
      </div>
      <NewRule open={adding} onClose={() => setAdding(false)} onDone={() => rules.reload()} />
    </div>
  );
}

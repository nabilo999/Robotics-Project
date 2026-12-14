import { useEffect, useState } from "react";
import { api } from "./vendor/nav/api";
import { describeRobot } from "./assistant-context";
import { localStretch } from "./connection";

export default function LocalAssistant({ snapshot, navEnabled }) {
  const [summary, setSummary] = useState("");
  async function interpret() {
    setPending("status");
    setStatus("");
    let task;
    if (navEnabled && !snapshot.demo) {
      try {
        task = await api("/api/automation", { signal: AbortSignal.timeout(2000) });
      } catch {
        setStatus("Navigation status unavailable.");
      }
    }
    const report = describeRobot({ ...snapshot, task });
    setSummary(report);
    setPending("");
    return report;
  }
  const [services, setServices] = useState(null);
  const [messages, setMessages] = useState([]);
  const [question, setQuestion] = useState("");
  const [announcement, setAnnouncement] = useState("");
  const [pending, setPending] = useState("");
  const [status, setStatus] = useState("");
  useEffect(() => {
    const controller = new AbortController();
    fetch("/robot-assistant/", { signal: controller.signal }).then((response) => response.json())
      .then(setServices).catch(() => {});
    return () => controller.abort();
  }, []);
  async function request(action, payload) {
    setPending(action);
    setStatus("");
    try {
      const response = await fetch("/robot-assistant/" + action, { method: "POST",
        headers: { "Content-Type": "application/json" }, body: JSON.stringify(payload) });
      const result = await response.json();
      if (!response.ok) throw Error(result.error);
      return result;
    } catch (error) {
      setStatus(error.message);
      return null;
    } finally {
      setPending("");
    }
  }
  async function ask(event) {
    event.preventDefault();
    const next = [...messages, { role: "user", content: question.trim() }].slice(-9);
    const context = await interpret();
    const result = await request("chat", { messages: next, context });
    if (result) {
      setMessages([...next, { role: "assistant", content: result.reply }]);
      setQuestion("");
    }
  }
  async function speak(event) {
    event.preventDefault();
    if (await request("speak", { text: announcement.trim() })) setStatus("Announcement finished.");
  }
  return <details className="monitor-assistant">
    <summary>Local assistant and announcements</summary>
    <button type="button" className="secondary" disabled={!!pending} onClick={interpret}>Summarize current status</button>
    {summary && <p role="status">{summary}</p>}
    {services?.model ? <form onSubmit={ask}>
      <small>{services.model} · Includes current status and estimated camera labels</small>
      <ul>{messages.map((message, index) => <li key={index}>{message.role === "user" ? "You" : "Assistant"} · {message.content}</li>)}</ul>
      <label className="field">Ask the local assistant
        <input value={question} maxLength={700} onChange={(event) => setQuestion(event.target.value)} />
      </label>
      <button type="submit" className="secondary" disabled={!!pending || !question.trim()}>Ask</button>
      {messages.length > 0 && <button type="button" className="secondary"
        onClick={() => setAnnouncement(messages.at(-1).content.slice(0, 500))}>Use reply as announcement</button>}
    </form> : <p>Configure STRETCH_CHAT_MODEL to enable local questions.</p>}
    {localStretch && services?.speaker && <form onSubmit={speak}>
      <label className="field">Announcement text
        <textarea value={announcement} onChange={(event) => setAnnouncement(event.target.value)} maxLength={500} />
      </label>
      <button type="button" className="secondary" onClick={() => setAnnouncement("Please leave this area and follow the lab staff's instructions.")}>Use leave-area message</button>
      <button type="submit" className="secondary" disabled={!!pending || !announcement.trim()}>Play on Stretch</button>
    </form>}
    {(pending || status) && <p role="status">{pending ? "Working…" : status}</p>}
  </details>;
}

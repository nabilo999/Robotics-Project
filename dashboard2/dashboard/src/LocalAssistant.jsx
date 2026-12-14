import { useEffect, useRef, useState } from "react";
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
  const log = useRef(null);
  const speaker = localStretch && services?.speaker;
  const progress = { status: "Reading status…", chat: "Waiting for reply…", speak: "Playing announcement…" };
  useEffect(() => {
    if (log.current) log.current.scrollTop = log.current.scrollHeight;
  }, [messages]);
  const [question, setQuestion] = useState("");
  const [announcement, setAnnouncement] = useState("");
  const [pending, setPending] = useState("");
  const [status, setStatus] = useState("");
  useEffect(() => {
    const controller = new AbortController();
    fetch("/robot-assistant/", { signal: controller.signal }).then((response) => response.json())
      .then(setServices).catch(() => {
        if (!controller.signal.aborted) setServices({ model: null, speaker: false });
      });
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
    const result = await request("speak", { text: announcement.trim() });
    if (result) setStatus(result.spoken ? "Announcement finished." : "Playback interrupted.");
  }
  return <details className="monitor-assistant">
    <summary>Local assistant{speaker && " and announcements"}</summary>
    <div className="assistant-body">
      <button type="button" className="secondary" disabled={!!pending} onClick={interpret}>Summarize status</button>
      {summary && <p role="status">{summary}</p>}
      {services?.model ? <form onSubmit={ask}>
        {messages.length > 0 && <ul className="assistant-log" role="log" ref={log} aria-label="Conversation">
          {messages.map((message, index) => <li key={index}>
            <strong>{message.role === "user" ? "You" : "Assistant"}</strong>{message.content}
          </li>)}
        </ul>}
        <label className="field">
          <span className="assistant-label">Question <small>{services.model}</small></span>
          <input aria-label="Question" value={question} maxLength={700} disabled={!!pending} onChange={(event) => setQuestion(event.target.value)} />
        </label>
        <div className="assistant-actions">
          <button type="submit" className="primary" disabled={!!pending || !question.trim()}>Ask</button>
          {speaker && messages.length > 0 && <button type="button" className="secondary" disabled={!!pending}
            onClick={() => setAnnouncement(messages.at(-1).content.slice(0, 500))}>Use reply as announcement</button>}
        </div>
      </form> : services && <p>Local chat unavailable.</p>}
      {speaker && <form onSubmit={speak}>
        <label className="field">Announcement
          <textarea value={announcement} rows={3} disabled={pending === "speak"}
            onChange={(event) => setAnnouncement(event.target.value)} maxLength={500} />
        </label>
        <div className="assistant-actions">
          <button type="button" className="secondary" disabled={pending === "speak"}
            onClick={() => setAnnouncement("Please leave this area and follow the lab staff's instructions.")}>Leave-area preset</button>
          <button type="submit" className="primary" disabled={!!pending || !announcement.trim()}>Play on Stretch</button>
        </div>
      </form>}
      {(pending || status) && <p role="status">{pending ? progress[pending] : status}</p>}
    </div>
  </details>;
}

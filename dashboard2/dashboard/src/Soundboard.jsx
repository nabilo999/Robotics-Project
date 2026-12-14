import React, { useEffect, useRef, useState } from "react";
import { createPortal } from "react-dom";
import { Volume2 } from "lucide-react";
import { localStretch, session } from "./connection";

export default function Soundboard() {
  const sample = useRef(null);
  const board = useRef(null);
  const [files, setFiles] = useState(null);
  const [clips, setClips] = useState([]);
  const [message, setMessage] = useState("");
  const request = useRef(0);

  async function openBoard() {
    const id = ++request.current;
    setFiles(null);
    setClips([]);
    setMessage("Loading sounds…");
    board.current.showModal();
    try {
      const response = await fetch("/robot-soundboard/");
      const result = await response.json();
      if (!response.ok) throw Error(result.error);
      if (id !== request.current) return;
      setFiles(result.files);
      setClips(result.clips ?? []);
      setMessage(result.files.length || result.clips?.length ? "" : "No clips available.");
    } catch (error) {
      if (id === request.current) setMessage(error.message);
    }
  }

  async function play(file, label = file) {
    const id = ++request.current;
    setMessage("Playing " + label);
    try {
      if (session.mode === "demo") {
        sample.current?.pause();
        const audio = new Audio("/robot-soundboard/sample?file=" + encodeURIComponent(file));
        sample.current = audio;
        audio.onended = () => { if (id === request.current) setMessage(""); };
        await audio.play();
        return;
      }
      const response = await fetch("/robot-soundboard/play?file=" + encodeURIComponent(file), { method: "POST" });
      const result = await response.json();
      if (!response.ok) throw Error(result.error);
      if (id === request.current) setMessage("");
    } catch (error) {
      if (id === request.current) setMessage(error.message);
    }
  }

  useEffect(() => () => {
    request.current++;
    sample.current?.pause();
  }, []);
  function onClose() {
    request.current++;
    sample.current?.pause();
  }
  return <>
    <button type="button" disabled={!localStretch && session.mode !== "demo"} onClick={openBoard}>
      <Volume2 aria-hidden="true" />Soundboard
    </button>
    {createPortal(<dialog ref={board} className="dashboard-dialog audio-panel" aria-label="Soundboard" onClose={onClose}>
      <header>
        <h2>Soundboard</h2>
        <button type="button" className="secondary" onClick={() => board.current.close()}>Close</button>
      </header>
      {message && <p role="status">{message}</p>}
      <div className="audio-categories">
        {[...new Set(clips.map(clip => clip.category))].map(category =>
          <details key={category} open={category === "Presentation"}>
            <summary>{category}</summary>
            <div className="audio-clips">{clips.filter(clip => clip.category === category).map(clip =>
              <button key={clip.file} type="button" className="secondary" title={clip.line}
                onClick={() => play(clip.file, clip.title || clip.line)}>{clip.title || clip.line}</button>
            )}</div>
          </details>)}
        {files?.length > 0 && <div className="audio-clips">{files.map(file =>
          <button key={file} type="button" className="secondary" onClick={() => play(file)}>
            {file.replace(/\.mp3$/i, "")}
          </button>
        )}</div>}
      </div>
    </dialog>, document.body)}
  </>;
}

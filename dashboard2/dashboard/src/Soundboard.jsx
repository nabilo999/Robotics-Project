import React, { useEffect, useRef, useState } from "react";
import { Ellipsis, Volume2 } from "lucide-react";
import { localStretch, session } from "./connection";

export default function Soundboard() {
  const menu = useRef(null);
  const board = useRef(null);
  const [files, setFiles] = useState(null);
  const [message, setMessage] = useState("");
  const request = useRef(0);

  async function openBoard() {
    const id = ++request.current;
    setFiles(null);
    setMessage("Loading sounds…");
    board.current.showModal();
    try {
      const response = await fetch("/robot-soundboard/");
      const result = await response.json();
      if (!response.ok) throw Error(result.error);
      if (id !== request.current) return;
      setFiles(result.files);
      setMessage(result.files.length ? "" : "Add MP3s to the soundboard folder.");
    } catch (error) {
      if (id === request.current) setMessage(error.message);
    }
  }

  async function play(file) {
    const id = ++request.current;
    setMessage("Playing " + file);
    try {
      if (session.mode === "demo") {
        await new Audio("/robot-soundboard/sample?file=" + encodeURIComponent(file)).play();
        if (id === request.current) setMessage("Playing sample " + file);
        return;
      }
      const response = await fetch("/robot-soundboard/play?file=" + encodeURIComponent(file), { method: "POST" });
      const result = await response.json();
      if (!response.ok) throw Error(result.error);
      if (id === request.current) setMessage(result.played ? "Played " + file : "");
    } catch (error) {
      if (id === request.current) setMessage(error.message);
    }
  }

  useEffect(() => () => { request.current++; }, []);
  return <>
    <button type="button" disabled={!localStretch && session.mode !== "demo"} onClick={() => menu.current.showModal()}>
      <Ellipsis aria-hidden="true" />Other
    </button>
    <dialog ref={menu} className="dashboard-dialog soundboard-dialog" aria-label="Other controls">
      <h2>Other controls</h2>
      <button type="button" className="secondary" onClick={openBoard}><Volume2 size={18} /> Soundboard</button>
      <form method="dialog"><button className="secondary">Close</button></form>
    </dialog>
    <dialog ref={board} className="dashboard-dialog soundboard-dialog" aria-label="Soundboard">
      <h2>Soundboard</h2>
      <div className="soundboard-clips">{files?.map(file =>
        <button key={file} type="button" className="secondary" onClick={() => play(file)}>
          {file.replace(/\.mp3$/i, "")}
        </button>
      )}</div>
      <p role="status">{message}</p>
      <form method="dialog"><button className="secondary">Back</button></form>
    </dialog>
  </>;
}

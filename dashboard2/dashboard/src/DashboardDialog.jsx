import React, { useEffect, useRef } from "react";

export default function DashboardDialog({ title, children, onClose }) {
  const dialogRef = useRef(null);

  useEffect(() => {
    const dialog = dialogRef.current;
    const opener = document.activeElement;
    dialog.showModal();
    return () => {
      dialog.close();
      if (opener?.isConnected) opener.focus();
    };
  }, []);

  return (
    <dialog
      ref={dialogRef}
      className="dashboard-dialog"
      aria-labelledby="dashboard-dialog-title"
      onCancel={(event) => {
        event.preventDefault();
        onClose();
      }}
    >
      <h2 id="dashboard-dialog-title">{title}</h2>
      {children}
    </dialog>
  );
}

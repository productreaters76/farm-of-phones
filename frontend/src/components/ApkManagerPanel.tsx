import React, { useState } from "react";
import type { ApkFileItem } from "../types/protocol";

interface Props {
  apps: ApkFileItem[];
  hasDevice: boolean;
  onUploadApk: (filename: string, contentBase64: string) => Promise<void>;
  onInstallApk: (filename: string) => Promise<void>;
}

function arrayBufferToBase64(buffer: ArrayBuffer): string {
  const bytes = new Uint8Array(buffer);
  let binary = "";
  const chunk = 0x8000;
  for (let i = 0; i < bytes.length; i += chunk) {
    binary += String.fromCharCode(...bytes.subarray(i, i + chunk));
  }
  return btoa(binary);
}

export const ApkManagerPanel: React.FC<Props> = ({
  apps,
  hasDevice,
  onUploadApk,
  onInstallApk,
}) => {
  const [busyFile, setBusyFile] = useState<string>("");
  const [notice, setNotice] = useState<string>("");

  const handleFileChange = async (e: React.ChangeEvent<HTMLInputElement>) => {
    const file = e.target.files?.[0];
    if (!file) return;
    setBusyFile(file.name);
    setNotice("");
    try {
      const buf = await file.arrayBuffer();
      await onUploadApk(file.name, arrayBufferToBase64(buf));
      setNotice(`APK «${file.name}» загружен в ./apps/ (доступен для шага ensure_app и установки).`);
    } finally {
      setBusyFile("");
      e.target.value = "";
    }
  };

  const handleInstallClick = async (filename: string) => {
    setBusyFile(filename);
    setNotice("");
    try {
      await onInstallApk(filename);
      setNotice(`APK «${filename}» успешно установлен на телефон!`);
    } finally {
      setBusyFile("");
    }
  };

  return (
    <section className="card-panel" aria-label="Каталог APK приложений">
      <div className="panel-title-row">
        <h2>Приложения (.apk) для телефона и шагов ensure_app</h2>
        <div className="inline-actions">
          <label className="btn btn-secondary file-upload-btn">
            {busyFile ? `Загрузка ${busyFile}...` : "+ Загрузить .apk в ./apps/"}
            <input type="file" accept=".apk" onChange={(e) => void handleFileChange(e)} hidden />
          </label>
        </div>
      </div>

      {notice && <div className="validation-banner ok">{notice}</div>}

      {apps.length === 0 ? (
        <p style={{ margin: "0.3rem 0", opacity: 0.78, fontSize: "0.9rem" }}>
          В папке <code>./apps/</code> пока нет APK-файлов. Загрузите любой <code>.apk</code> кнопкой выше, чтобы установить его в 1 клик или использовать в шаге <code>ensure_app</code>.
        </p>
      ) : (
        <div style={{ display: "flex", flexWrap: "wrap", gap: "0.5rem", marginTop: "0.4rem" }}>
          {apps.map((item) => {
            const mb = (item.size_bytes / (1024 * 1024)).toFixed(2);
            const isBusy = busyFile === item.filename;
            return (
              <div
                key={item.filename}
                style={{
                  display: "flex",
                  alignItems: "center",
                  gap: "0.5rem",
                  padding: "0.35rem 0.65rem",
                  borderRadius: "8px",
                  background: "rgba(255,255,255,0.05)",
                  border: "1px solid rgba(255,255,255,0.12)",
                }}
              >
                <span>
                  <strong>{item.filename}</strong> ({mb} МБ)
                </span>
                <button
                  type="button"
                  className="mini-action-btn"
                  disabled={!hasDevice || Boolean(busyFile)}
                  onClick={() => void handleInstallClick(item.filename)}
                >
                  {isBusy ? "Установка..." : "Установить на телефон"}
                </button>
              </div>
            );
          })}
        </div>
      )}
    </section>
  );
};

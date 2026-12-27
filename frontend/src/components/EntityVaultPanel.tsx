import React, { useState } from "react";
import type {
  DeviceEntityRecord,
  EntityCredentialPublicDto,
  UpsertEntityCredentialPayload,
} from "../types/protocol";

interface Props {
  entities: DeviceEntityRecord[];
  credentials: EntityCredentialPublicDto[];
  selectedDeviceId: string;
  onSaveCredential: (payload: UpsertEntityCredentialPayload) => Promise<void>;
  onDeleteCredential: (deviceId: string, serviceDomain: string) => Promise<void>;
  onRefresh: () => Promise<void>;
}

export const EntityVaultPanel: React.FC<Props> = ({
  entities,
  credentials,
  selectedDeviceId,
  onSaveCredential,
  onDeleteCredential,
  onRefresh,
}) => {
  const [deviceId, setDeviceId] = useState<string>(selectedDeviceId || "*");
  const [serviceDomain, setServiceDomain] = useState<string>("google.com");
  const [login, setLogin] = useState<string>("");
  const [password, setPassword] = useState<string>("");
  const [saving, setSaving] = useState<boolean>(false);

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!login.trim() || !serviceDomain.trim()) return;
    setSaving(true);
    try {
      await onSaveCredential({
        device_id: deviceId.trim() || "*",
        service_domain: serviceDomain.trim(),
        login: login.trim(),
        password,
      });
      setLogin("");
      setPassword("");
    } finally {
      setSaving(false);
    }
  };

  return (
    <div className="drawer-stack" data-testid="entity-vault-panel">
      <div className="inline-actions">
        <span className="meta-badge">
          Телефонов-сущностей: {entities.length} • Доступов: {credentials.length}
        </span>
        <button
          type="button"
          className="mini-action-btn"
          onClick={() => void onRefresh()}
        >
          🔄 Обновить БД
        </button>
      </div>

      {entities.length > 0 && (
        <div className="entity-list-box">
          <strong>📱 Зарегистрированные смартфоны (Сущности):</strong>
          <ul className="coach-tips-list">
            {entities.map((ent) => (
              <li key={ent.device_id}>
                <strong>{ent.display_name || ent.device_id}</strong> ({ent.device_id})
                {ent.model ? ` • ${ent.model}` : ""}
              </li>
            ))}
          </ul>
        </div>
      )}

      <form className="drawer-stack" onSubmit={(e) => void handleSubmit(e)}>
        <strong>➕ Добавить / обновить доступ сущности в БД:</strong>
        <div className="var-field">
          <label htmlFor="vault-device-id">Телефон-сущность (ID или * для общих):</label>
          <select
            id="vault-device-id"
            value={deviceId}
            onChange={(e) => setDeviceId(e.target.value)}
          >
            {selectedDeviceId && (
              <option value={selectedDeviceId}>
                Текущий смартфон ({selectedDeviceId})
              </option>
            )}
            {entities
              .filter((ent) => ent.device_id !== selectedDeviceId)
              .map((ent) => (
                <option key={ent.device_id} value={ent.device_id}>
                  {ent.display_name || ent.device_id} ({ent.device_id})
                </option>
              ))}
            <option value="*">* (Общий резервный пул фермы)</option>
          </select>
        </div>

        <div className="var-field">
          <label htmlFor="vault-domain">Сервис / Домен (google.com, ya.ru, proton.me):</label>
          <input
            id="vault-domain"
            type="text"
            value={serviceDomain}
            onChange={(e) => setServiceDomain(e.target.value)}
            placeholder="google.com / ya.ru / proton.me / automationexercise.com"
          />
        </div>

        <div className="var-field">
          <label htmlFor="vault-login">Логин / Email:</label>
          <input
            id="vault-login"
            type="text"
            value={login}
            onChange={(e) => setLogin(e.target.value)}
            placeholder="user@example.com"
          />
        </div>

        <div className="var-field">
          <label htmlFor="vault-password">Пароль:</label>
          <input
            id="vault-password"
            type="password"
            value={password}
            onChange={(e) => setPassword(e.target.value)}
            placeholder="••••••••"
          />
        </div>

        <button
          type="submit"
          className="btn btn-primary btn-compact"
          disabled={saving || !login.trim()}
        >
          {saving ? "⏳ Сохранение..." : "💾 Записать доступ в БД"}
        </button>
      </form>

      <div className="drawer-stack">
        <strong>🔐 Сохранённые доступы в EntityVaultDB:</strong>
        {credentials.length === 0 ? (
          <div className="popover-sub">В базе пока нет сохранённых доступов.</div>
        ) : (
          credentials.map((cred) => (
            <div
              key={`${cred.device_id}:${cred.service_domain}`}
              className="vault-cred-card"
            >
              <div>
                <strong>{cred.service_domain}</strong> •{" "}
                <span className="meta-badge">
                  {cred.device_id === "*" ? "Общий (*)" : cred.device_id}
                </span>
              </div>
              <div className="popover-sub">
                Логин: <strong>{cred.login}</strong> • Пароль:{" "}
                {cred.has_password ? cred.masked_password : "не задан"}
              </div>
              <button
                type="button"
                className="mini-action-btn danger"
                onClick={() =>
                  void onDeleteCredential(cred.device_id, cred.service_domain)
                }
              >
                🗑 Удалить
              </button>
            </div>
          ))
        )}
      </div>
    </div>
  );
};

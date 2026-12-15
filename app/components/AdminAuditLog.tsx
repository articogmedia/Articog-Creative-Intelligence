"use client";

import { useEffect, useState } from "react";
import { getAuditLog, type AuditLogEventResponse } from "../lib/api";

export default function AdminAuditLog() {
  const [events, setEvents] = useState<AuditLogEventResponse[]>([]);
  const [error, setError] = useState("");
  const [loaded, setLoaded] = useState(false);

  useEffect(() => {
    let active = true;
    getAuditLog()
      .then((response) => {
        if (active) setEvents(response.events);
      })
      .catch((reason: unknown) => {
        if (active) {
          setError(reason instanceof Error ? reason.message : "The audit log could not be loaded.");
        }
      })
      .finally(() => {
        if (active) setLoaded(true);
      });
    return () => {
      active = false;
    };
  }, []);

  return (
    <section className="card recent-reviews-card" aria-label="Admin audit log">
      <div className="section-heading">
        <div>
          <h2 className="section-title">Admin audit log</h2>
          <p className="small muted section-caption">
            Recent logins, approvals, decision changes, rubric changes, and deletions
          </p>
        </div>
      </div>
      {error ? (
        <p className="error-message" role="alert">{error}</p>
      ) : !loaded ? (
        <p className="small muted" role="status">Loading audit events…</p>
      ) : events.length === 0 ? (
        <p className="small muted" role="status">No audit events have been recorded yet.</p>
      ) : (
        <div className="table-scroll" role="region" aria-label="Audit events" tabIndex={0}>
          <table className="table">
            <thead>
              <tr>
                <th scope="col">When</th>
                <th scope="col">Actor</th>
                <th scope="col">Action</th>
                <th scope="col">Entity</th>
                <th scope="col">Details</th>
              </tr>
            </thead>
            <tbody>
              {events.map((event) => (
                <tr key={event.id}>
                  <td>{new Date(event.created_at).toLocaleString()}</td>
                  <td>{event.actor_email}</td>
                  <td>{event.action}</td>
                  <td>{event.entity_type}{event.entity_id ? ` · ${event.entity_id}` : ""}</td>
                  <td>{Object.keys(event.details_json).length ? JSON.stringify(event.details_json) : "—"}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </section>
  );
}

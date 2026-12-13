"use client";

import React, { useMemo, useState } from "react";
import { Card } from "@/components/ui/Card";
import { Badge } from "@/components/ui/Badge";
import { AlertTriangle, ChevronDown, ChevronRight, FileText, Search, TrendingUp } from "lucide-react";

export interface LabObservationItem {
  test: string;
  latest: string;
  normal: string;
  status: string;
  date: string;
  bundleId?: string;
  filename?: string;
  facility?: string;
  sourceTrust?: string;
  unitConverted?: boolean;
}

interface LabTrendsSectionProps {
  observations: LabObservationItem[];
  isLive: boolean;
  derivedEgfr?: { egfr: number; unit: string; stage: string; equation: string } | null;
  velocityAlerts?: Array<{ test_name: string; severity: string; message: string }>;
}

function statusBadgeVariant(status: string): "rose" | "amber" | "emerald" | "blue" {
  if (status === "High" || status === "Elevated") return "rose";
  if (status === "Low") return "amber";
  if (status === "Normal") return "emerald";
  return "blue";
}

export function LabTrendsSection({ observations, isLive, derivedEgfr, velocityAlerts }: LabTrendsSectionProps) {
  const [viewMode, setViewMode] = useState<"report" | "trend">("report");
  const [searchTerm, setSearchTerm] = useState("");
  const [flaggedOnly, setFlaggedOnly] = useState(false);
  const [expandedReports, setExpandedReports] = useState<Record<string, boolean>>({});

  const flaggedItems = useMemo(
    () => observations.filter((o) => o.status === "High" || o.status === "Low" || o.status === "Elevated"),
    [observations]
  );

  const filtered = useMemo(() => {
    const q = searchTerm.trim().toLowerCase();
    return observations.filter((o) => {
      if (flaggedOnly && o.status !== "High" && o.status !== "Low" && o.status !== "Elevated") {
        return false;
      }
      if (q && !o.test.toLowerCase().includes(q) && !(o.facility || "").toLowerCase().includes(q)) {
        return false;
      }
      return true;
    });
  }, [observations, searchTerm, flaggedOnly]);

  const groupedByReport = useMemo(() => {
    const map = new Map<
      string,
      { key: string; date: string; facility: string; filename: string; items: LabObservationItem[]; flaggedCount: number }
    >();
    for (const item of filtered) {
      const key = item.bundleId || item.filename || item.date;
      if (!map.has(key)) {
        map.set(key, {
          key,
          date: item.date,
          facility: item.facility || "Uploaded Lab Report",
          filename: item.filename || "Lab Record",
          items: [],
          flaggedCount: 0,
        });
      }
      const group = map.get(key)!;
      group.items.push(item);
      if (item.status === "High" || item.status === "Low" || item.status === "Elevated") {
        group.flaggedCount += 1;
      }
    }
    return Array.from(map.values());
  }, [filtered]);

  const groupedByTest = useMemo(() => {
    const map = new Map<string, LabObservationItem[]>();
    for (const item of filtered) {
      const list = map.get(item.test) || [];
      list.push(item);
      map.set(item.test, list);
    }
    return Array.from(map.entries());
  }, [filtered]);

  const toggleReport = (key: string, defaultOpen: boolean) => {
    setExpandedReports((prev) => ({
      ...prev,
      [key]: !(prev[key] ?? defaultOpen),
    }));
  };

  return (
    <div className="space-y-4">
      {(derivedEgfr || (velocityAlerts && velocityAlerts.length > 0)) && (
        <div className="grid grid-cols-1 md:grid-cols-2 gap-3">
          {derivedEgfr && (
            <div className="p-3 bg-blue-50 border border-blue-200 rounded-xl text-xs flex items-center justify-between">
              <div>
                <div className="font-semibold text-blue-900">Derived {derivedEgfr.equation} eGFR</div>
                <div className="text-[11px] text-blue-700">{derivedEgfr.stage}</div>
              </div>
              <Badge variant="blue">
                {derivedEgfr.egfr} {derivedEgfr.unit}
              </Badge>
            </div>
          )}
          {velocityAlerts && velocityAlerts.length > 0 && (
            <div className="p-3 bg-rose-50 border border-rose-200 rounded-xl text-xs space-y-1">
              <div className="font-semibold text-rose-900 flex items-center space-x-1.5">
                <AlertTriangle className="h-3.5 w-3.5 text-rose-600" />
                <span>Organ-Trend Velocity Alerts</span>
              </div>
              {velocityAlerts.map((v, i) => (
                <div key={i} className="text-[11px] text-rose-800">{v.message}</div>
              ))}
            </div>
          )}
        </div>
      )}
      {flaggedItems.length > 0 && (
        <div className="p-4 bg-amber-50 border border-amber-200 rounded-xl space-y-2">
          <div className="flex items-center space-x-2 text-xs font-semibold text-amber-900 uppercase tracking-wider">
            <AlertTriangle className="h-4 w-4 text-amber-600" />
            <span>Attention Needed — {flaggedItems.length} Out-of-Range Parameter(s)</span>
          </div>
          <div className="flex flex-wrap gap-2">
            {flaggedItems.slice(0, 8).map((item, idx) => (
              <div
                key={idx}
                className="px-2.5 py-1.5 bg-white border border-amber-200 rounded-lg text-xs flex items-center space-x-2"
              >
                <span className="font-semibold text-slate-900">{item.test}:</span>
                <span className="font-bold text-rose-700">{item.latest}</span>
                <span className="text-slate-400">(ref {item.normal})</span>
                <Badge variant={statusBadgeVariant(item.status)}>{item.status}</Badge>
              </div>
            ))}
          </div>
        </div>
      )}

      <Card
        title="Lab Trends & Diagnostic Metrics"
        subtitle={
          isLive
            ? "Grouped by source report for full traceability — click a report to expand"
            : "Sample longitudinal lab records (upload a report above to see live data)"
        }
        action={
          <div className="flex items-center space-x-1 bg-slate-100 p-1 rounded-lg text-xs">
            <button
              type="button"
              onClick={() => setViewMode("report")}
              className={`px-2.5 py-1 rounded-md font-medium transition-colors ${
                viewMode === "report" ? "bg-white text-slate-900 shadow-sm" : "text-slate-600"
              }`}
            >
              <FileText className="inline h-3.5 w-3.5 mr-1" />
              By Report
            </button>
            <button
              type="button"
              onClick={() => setViewMode("trend")}
              className={`px-2.5 py-1 rounded-md font-medium transition-colors ${
                viewMode === "trend" ? "bg-white text-slate-900 shadow-sm" : "text-slate-600"
              }`}
            >
              <TrendingUp className="inline h-3.5 w-3.5 mr-1" />
              By Test Trend
            </button>
          </div>
        }
      >
        {/* Filter bar */}
        <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-3 mb-4">
          <div className="relative flex-1 max-w-sm">
            <Search className="h-4 w-4 absolute left-3 top-2.5 text-slate-400" />
            <input
              type="text"
              value={searchTerm}
              onChange={(e) => setSearchTerm(e.target.value)}
              placeholder="Search test name or lab..."
              className="w-full pl-9 pr-3 py-1.5 text-xs border border-slate-300 rounded-lg focus:outline-none focus:ring-2 focus:ring-blue-500"
            />
          </div>
          <label className="inline-flex items-center space-x-2 text-xs text-slate-700 cursor-pointer">
            <input
              type="checkbox"
              checked={flaggedOnly}
              onChange={(e) => setFlaggedOnly(e.target.checked)}
              className="rounded border-slate-300 text-blue-600 focus:ring-blue-500"
            />
            <span>Show out-of-range only ({flaggedItems.length})</span>
          </label>
        </div>

        {viewMode === "report" ? (
          <div className="space-y-3">
            {groupedByReport.map((group, gIdx) => {
              const isOpen = expandedReports[group.key] ?? gIdx === 0;
              return (
                <div key={group.key} className="border border-slate-200 rounded-lg overflow-hidden">
                  <button
                    type="button"
                    onClick={() => toggleReport(group.key, gIdx === 0)}
                    className="w-full px-4 py-3 bg-slate-50 hover:bg-slate-100/70 flex items-center justify-between text-left transition-colors"
                  >
                    <div className="flex items-center space-x-2.5">
                      {isOpen ? (
                        <ChevronDown className="h-4 w-4 text-slate-500" />
                      ) : (
                        <ChevronRight className="h-4 w-4 text-slate-500" />
                      )}
                      <div>
                        <div className="text-xs font-semibold text-slate-900">
                          {group.date} • {group.facility}
                        </div>
                        <div className="text-[11px] text-slate-500">{group.filename}</div>
                      </div>
                    </div>
                    <div className="flex items-center space-x-2">
                      {group.flaggedCount > 0 && (
                        <Badge variant="rose">{group.flaggedCount} flagged</Badge>
                      )}
                      <Badge variant="blue">{group.items.length} tests</Badge>
                    </div>
                  </button>

                  {isOpen && (
                    <div className="overflow-x-auto">
                      <table className="w-full text-xs text-left">
                        <thead className="bg-white border-b border-slate-200 text-slate-500 uppercase text-[10px]">
                          <tr>
                            <th className="py-2 px-4">Test Name</th>
                            <th className="py-2 px-4">Result</th>
                            <th className="py-2 px-4">Reference Range</th>
                            <th className="py-2 px-4">Status</th>
                          </tr>
                        </thead>
                        <tbody className="divide-y divide-slate-100 bg-white">
                          {group.items.map((item, idx) => (
                            <tr key={idx} className="hover:bg-slate-50/70">
                              <td className="py-2 px-4 font-medium text-slate-900">{item.test}</td>
                              <td className="py-2 px-4 font-semibold text-slate-900">{item.latest}</td>
                              <td className="py-2 px-4 text-slate-500">{item.normal}</td>
                              <td className="py-2 px-4">
                                <Badge variant={statusBadgeVariant(item.status)}>{item.status}</Badge>
                              </td>
                            </tr>
                          ))}
                        </tbody>
                      </table>
                    </div>
                  )}
                </div>
              );
            })}
          </div>
        ) : (
          <div className="divide-y divide-slate-100">
            {groupedByTest.map(([testName, readings]) => {
              const latest = readings[0];
              return (
                <div key={testName} className="py-3 space-y-1.5">
                  <div className="flex items-center justify-between">
                    <div className="text-sm font-semibold text-slate-900">{testName}</div>
                    <div className="flex items-center space-x-2">
                      <span className="text-sm font-bold text-slate-900">{latest.latest}</span>
                      <Badge variant={statusBadgeVariant(latest.status)}>{latest.status}</Badge>
                    </div>
                  </div>
                  <div className="space-y-1 pl-3 border-l-2 border-slate-200">
                    {readings.map((r, idx) => (
                      <div key={idx} className="text-[11px] text-slate-500 flex justify-between">
                        <span>
                          {r.date} • {r.facility || "Lab"} ({r.filename || "Report"})
                        </span>
                        <span>
                          {r.latest} (ref: {r.normal})
                        </span>
                      </div>
                    ))}
                  </div>
                </div>
              );
            })}
          </div>
        )}
      </Card>
    </div>
  );
}

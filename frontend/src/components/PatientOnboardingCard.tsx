"use client";

import React, { useState } from "react";
import { patientApi } from "@/lib/api";
import { Card } from "@/components/ui/Card";
import { Button } from "@/components/ui/Button";
import { UserCheck, AlertTriangle } from "lucide-react";

interface PatientOnboardingCardProps {
  defaultEmail?: string;
  defaultName?: string;
  onComplete: (profile: any) => void;
}

export function PatientOnboardingCard({
  defaultEmail = "",
  defaultName = "",
  onComplete,
}: PatientOnboardingCardProps) {
  const nameParts = defaultName.trim().split(/\s+/);
  const [firstName, setFirstName] = useState(nameParts[0] || "");
  const [lastName, setLastName] = useState(nameParts.slice(1).join(" ") || "");
  const [dateOfBirth, setDateOfBirth] = useState("");
  const [gender, setGender] = useState("male");
  const [bloodGroup, setBloodGroup] = useState("");
  const [contactPhone, setContactPhone] = useState("");
  const [contactEmail, setContactEmail] = useState(defaultEmail);
  const [abhaNumber, setAbhaNumber] = useState("");
  const [abhaAddress, setAbhaAddress] = useState("");
  const [city, setCity] = useState("");
  const [stateName, setStateName] = useState("");
  const [pincode, setPincode] = useState("");
  const [emergencyName, setEmergencyName] = useState("");
  const [emergencyPhone, setEmergencyPhone] = useState("");
  const [insCompany, setInsCompany] = useState("");
  const [insPlan, setInsPlan] = useState("");
  const [insPolicyNo, setInsPolicyNo] = useState("");
  const [insStatus, setInsStatus] = useState("active");
  const [insValidUntil, setInsValidUntil] = useState("");
  const [saving, setSaving] = useState(false);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    setSaving(true);
    setErrorMsg(null);
    try {
      const payload = {
        first_name: firstName.trim(),
        last_name: lastName.trim() || null,
        date_of_birth: dateOfBirth,
        gender,
        blood_group: bloodGroup || null,
        contact_phone: contactPhone.trim(),
        contact_email: contactEmail.trim(),
        abha_number: abhaNumber.trim() || null,
        abha_address: abhaAddress.trim() || null,
        address: city || stateName || pincode ? { city, state: stateName, pincode } : null,
        emergency_contacts:
          emergencyName || emergencyPhone ? [{ name: emergencyName, phone: emergencyPhone }] : [],
        insurance: insCompany.trim()
          ? {
              company_name: insCompany.trim(),
              plan_name: insPlan.trim() || "Standard Health Plan",
              policy_number: insPolicyNo.trim() || null,
              status: insStatus,
              valid_until: insValidUntil || null,
            }
          : null,
      };
      const res = await patientApi.createProfile(payload);
      onComplete(res.data?.data || res.data);
    } catch (err: any) {
      setErrorMsg(
        err?.response?.data?.message || err?.response?.data?.detail || err?.message || "Failed to save profile"
      );
    } finally {
      setSaving(false);
    }
  };

  return (
    <Card
      title="Complete Your Patient Profile"
      subtitle="Required for first-time users so CCIP can verify that uploaded lab reports and clinical records belong to you"
    >
      <form onSubmit={handleSubmit} className="space-y-4">
        <div className="grid grid-cols-1 md:grid-cols-3 gap-4">
          <div>
            <label className="block text-xs font-medium text-slate-700 mb-1">First Name *</label>
            <input
              required
              value={firstName}
              onChange={(e) => setFirstName(e.target.value)}
              placeholder="Rohan"
              className="w-full px-3 py-2 text-sm border border-slate-300 rounded-lg focus:outline-none focus:ring-2 focus:ring-blue-500"
            />
          </div>
          <div>
            <label className="block text-xs font-medium text-slate-700 mb-1">Last Name *</label>
            <input
              required
              value={lastName}
              onChange={(e) => setLastName(e.target.value)}
              placeholder="Verma"
              className="w-full px-3 py-2 text-sm border border-slate-300 rounded-lg focus:outline-none focus:ring-2 focus:ring-blue-500"
            />
          </div>
          <div>
            <label className="block text-xs font-medium text-slate-700 mb-1">Date of Birth *</label>
            <input
              required
              type="date"
              value={dateOfBirth}
              onChange={(e) => setDateOfBirth(e.target.value)}
              className="w-full px-3 py-2 text-sm border border-slate-300 rounded-lg focus:outline-none focus:ring-2 focus:ring-blue-500"
            />
          </div>

          <div>
            <label className="block text-xs font-medium text-slate-700 mb-1">Gender *</label>
            <select
              value={gender}
              onChange={(e) => setGender(e.target.value)}
              className="w-full px-3 py-2 text-sm border border-slate-300 rounded-lg bg-white focus:outline-none focus:ring-2 focus:ring-blue-500"
            >
              <option value="male">Male</option>
              <option value="female">Female</option>
              <option value="other">Other</option>
            </select>
          </div>
          <div>
            <label className="block text-xs font-medium text-slate-700 mb-1">Phone Number *</label>
            <input
              required
              value={contactPhone}
              onChange={(e) => setContactPhone(e.target.value)}
              placeholder="+91 9876543210"
              className="w-full px-3 py-2 text-sm border border-slate-300 rounded-lg focus:outline-none focus:ring-2 focus:ring-blue-500"
            />
          </div>
          <div>
            <label className="block text-xs font-medium text-slate-700 mb-1">Email *</label>
            <input
              required
              type="email"
              value={contactEmail}
              onChange={(e) => setContactEmail(e.target.value)}
              placeholder="rohan@example.com"
              className="w-full px-3 py-2 text-sm border border-slate-300 rounded-lg focus:outline-none focus:ring-2 focus:ring-blue-500"
            />
          </div>

          <div>
            <label className="block text-xs font-medium text-slate-700 mb-1">ABHA Number</label>
            <input
              value={abhaNumber}
              onChange={(e) => setAbhaNumber(e.target.value)}
              placeholder="91-8842-1920-4102"
              className="w-full px-3 py-2 text-sm border border-slate-300 rounded-lg focus:outline-none focus:ring-2 focus:ring-blue-500"
            />
          </div>
          <div>
            <label className="block text-xs font-medium text-slate-700 mb-1">ABHA Address</label>
            <input
              value={abhaAddress}
              onChange={(e) => setAbhaAddress(e.target.value)}
              placeholder="rohan.verma@abdm"
              className="w-full px-3 py-2 text-sm border border-slate-300 rounded-lg focus:outline-none focus:ring-2 focus:ring-blue-500"
            />
          </div>
          <div>
            <label className="block text-xs font-medium text-slate-700 mb-1">Blood Group</label>
            <select
              value={bloodGroup}
              onChange={(e) => setBloodGroup(e.target.value)}
              className="w-full px-3 py-2 text-sm border border-slate-300 rounded-lg bg-white focus:outline-none focus:ring-2 focus:ring-blue-500"
            >
              <option value="">Select...</option>
              <option value="A+">A+</option>
              <option value="A-">A-</option>
              <option value="B+">B+</option>
              <option value="B-">B-</option>
              <option value="O+">O+</option>
              <option value="O-">O-</option>
              <option value="AB+">AB+</option>
              <option value="AB-">AB-</option>
            </select>
          </div>

          <div>
            <label className="block text-xs font-medium text-slate-700 mb-1">City</label>
            <input
              value={city}
              onChange={(e) => setCity(e.target.value)}
              placeholder="New Delhi"
              className="w-full px-3 py-2 text-sm border border-slate-300 rounded-lg focus:outline-none focus:ring-2 focus:ring-blue-500"
            />
          </div>
          <div>
            <label className="block text-xs font-medium text-slate-700 mb-1">State</label>
            <input
              value={stateName}
              onChange={(e) => setStateName(e.target.value)}
              placeholder="Delhi"
              className="w-full px-3 py-2 text-sm border border-slate-300 rounded-lg focus:outline-none focus:ring-2 focus:ring-blue-500"
            />
          </div>
          <div>
            <label className="block text-xs font-medium text-slate-700 mb-1">PIN Code</label>
            <input
              value={pincode}
              onChange={(e) => setPincode(e.target.value)}
              placeholder="110001"
              className="w-full px-3 py-2 text-sm border border-slate-300 rounded-lg focus:outline-none focus:ring-2 focus:ring-blue-500"
            />
          </div>

          <div>
            <label className="block text-xs font-medium text-slate-700 mb-1">Emergency Contact Name</label>
            <input
              value={emergencyName}
              onChange={(e) => setEmergencyName(e.target.value)}
              placeholder="Ananya Verma"
              className="w-full px-3 py-2 text-sm border border-slate-300 rounded-lg focus:outline-none focus:ring-2 focus:ring-blue-500"
            />
          </div>
          <div>
            <label className="block text-xs font-medium text-slate-700 mb-1">Emergency Contact Phone</label>
            <input
              value={emergencyPhone}
              onChange={(e) => setEmergencyPhone(e.target.value)}
              placeholder="+91 9811122233"
              className="w-full px-3 py-2 text-sm border border-slate-300 rounded-lg focus:outline-none focus:ring-2 focus:ring-blue-500"
            />
          </div>
          <div>
            <label className="block text-xs font-medium text-slate-700 mb-1">Insurance Company</label>
            <input
              value={insCompany}
              onChange={(e) => setInsCompany(e.target.value)}
              placeholder="Star Health / HDFC ERGO / PM-JAY"
              className="w-full px-3 py-2 text-sm border border-slate-300 rounded-lg focus:outline-none focus:ring-2 focus:ring-blue-500"
            />
          </div>
          <div>
            <label className="block text-xs font-medium text-slate-700 mb-1">Insurance Plan Name</label>
            <input
              value={insPlan}
              onChange={(e) => setInsPlan(e.target.value)}
              placeholder="Family Health Optima"
              className="w-full px-3 py-2 text-sm border border-slate-300 rounded-lg focus:outline-none focus:ring-2 focus:ring-blue-500"
            />
          </div>
          <div>
            <label className="block text-xs font-medium text-slate-700 mb-1">Policy Number</label>
            <input
              value={insPolicyNo}
              onChange={(e) => setInsPolicyNo(e.target.value)}
              placeholder="POL-2026-88412"
              className="w-full px-3 py-2 text-sm border border-slate-300 rounded-lg focus:outline-none focus:ring-2 focus:ring-blue-500"
            />
          </div>
          <div>
            <label className="block text-xs font-medium text-slate-700 mb-1">Insurance Status</label>
            <select
              value={insStatus}
              onChange={(e) => setInsStatus(e.target.value)}
              className="w-full px-3 py-2 text-sm border border-slate-300 rounded-lg bg-white focus:outline-none focus:ring-2 focus:ring-blue-500"
            >
              <option value="active">Active</option>
              <option value="inactive">Inactive</option>
              <option value="expired">Expired</option>
            </select>
          </div>
          <div>
            <label className="block text-xs font-medium text-slate-700 mb-1">Policy Valid Until</label>
            <input
              type="date"
              value={insValidUntil}
              onChange={(e) => setInsValidUntil(e.target.value)}
              className="w-full px-3 py-2 text-sm border border-slate-300 rounded-lg focus:outline-none focus:ring-2 focus:ring-blue-500"
            />
          </div>
        </div>

        {errorMsg && (
          <div className="p-3 bg-rose-50 border border-rose-200 rounded-lg text-xs text-rose-900 flex items-center space-x-2">
            <AlertTriangle className="h-4 w-4 text-rose-600 shrink-0" />
            <span>{errorMsg}</span>
          </div>
        )}

        <div className="flex justify-end">
          <Button type="submit" disabled={saving}>
            <UserCheck className="h-4 w-4 mr-1.5" />
            {saving ? "Saving Profile..." : "Save & Activate Patient Profile"}
          </Button>
        </div>
      </form>
    </Card>
  );
}

"use client";

import { Quote } from "lucide-react";
import type { EvidenceAnchor } from "../lib/contracts";
import { anchorPosition, sourceLabels } from "../lib/evidence";

interface Props { anchor: EvidenceAnchor; selectedId?: string; onSelect: (anchor: EvidenceAnchor) => void }
export default function EvidenceAnchorButton({ anchor, selectedId, onSelect }: Props) {
  return <button type="button" className="anchor-button" aria-pressed={selectedId === anchor.anchor_id} onClick={() => onSelect(anchor)}>
    <span><Quote size={15} aria-hidden="true" />证据 {anchor.anchor_id}</span><strong>{sourceLabels[anchor.source_type]}</strong>
    <span>{anchorPosition(anchor)}</span><q>{anchor.quote}</q>
  </button>;
}

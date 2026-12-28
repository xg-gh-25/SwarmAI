/**
 * SectionHeader — the heading of a part of the SwarmWS tree: its mark, name and how much it
 * holds. It folds the part, has the menu of the folder it stands for, and takes files of the
 * computer for it.
 *
 * @exports SectionHeader, SectionHeaderProps
 */
import React, { useState } from 'react';
import { hasFiles } from '../../hooks/useStrayDrops';
import { Chevron, Icon, type Hue } from '../look';

export interface SectionHeaderProps {
  label: string;
  icon: string;
  hue: Hue;
  count: number;
  isCollapsed: boolean;
  onToggle: () => void;
  onContextMenu?: (e: React.MouseEvent) => void;
  /** Files of the computer were dropped on it. */
  onFiles?: (data: DataTransfer) => void;
}

export const SectionHeader: React.FC<SectionHeaderProps> = React.memo(function SectionHeader({
  label, icon, hue, count, isCollapsed, onToggle, onContextMenu, onFiles,
}) {
  const [over, setOver] = useState(false);
  const takes = (e: React.DragEvent) => !!onFiles && hasFiles(e.dataTransfer);
  return (
    <div className="lk-sec" data-hue={hue}>
      <h4 className="ou-section-name">
        <button type="button" data-testid="section-header" className="ou-section text-left" aria-expanded={!isCollapsed}
          data-drag-over={over || undefined}
          onDragOver={(e) => { if (takes(e)) { e.preventDefault(); e.stopPropagation(); e.dataTransfer.dropEffect = 'copy'; setOver(true); } }}
          onDragLeave={() => setOver(false)}
          onDrop={(e) => { setOver(false); if (takes(e)) { e.preventDefault(); e.stopPropagation(); onFiles!(e.dataTransfer); } }}
          onClick={onToggle} onContextMenu={onContextMenu}>
          <span className="lk-mark"><Icon n={icon} size="xs" /></span>
          <span className="lk-cut">{label}</span>
          {count > 0 && <span className="lk-count">{count}</span>}
          <Chevron down />
        </button>
      </h4>
    </div>
  );
});

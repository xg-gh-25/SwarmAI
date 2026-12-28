/**
 * A task's name when its document was not read: a Swarm Run's is asked for by its id, any
 * other says how many runs it has. Never an id.
 *
 * Exports: useTaskTitle, useRunTitle
 */
import { useEffect, useState } from 'react';
import { useTranslation } from 'react-i18next';
import { swarmOutService } from '../../../services/swarmOut';
import { displayTitle } from '../title';
import type { TaskView } from './taskModel';

/** A Swarm Run's title; null until it is read. */
export function useRunTitle(runId: string | null | undefined): string | null {
  const [title, setTitle] = useState<string | null>(null);
  useEffect(() => {
    if (!runId) return undefined;
    let gone = false;
    Promise.resolve().then(() => swarmOutService.swarmRun(runId))
      .then((v) => { if (!gone && v?.title) setTitle(v.title); }).catch(() => { /* named by its count */ });
    return () => { gone = true; };
  }, [runId]);
  return title;
}

export function useTaskTitle(task: TaskView): string {
  const { t } = useTranslation();
  const read = useRunTitle(task.title === null ? task.runId : null);
  return task.title ?? (read ? displayTitle(read) : t('swarmOut.list.untitled', { count: task.rows.length }));
}

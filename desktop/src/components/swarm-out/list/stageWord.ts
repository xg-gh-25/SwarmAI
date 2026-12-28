/**
 * stageWord — a pipeline stage in the person's language, wherever one is named: a run of the
 * shared list, a pipeline in a chat, the evaluation. A stage this build does not know is said
 * as it is written.
 */
import { PIPELINE_STATIONS } from '../../layout/pipelineRows';

export const stageWord = (t: (key: string) => string, stage: string): string =>
  ((PIPELINE_STATIONS as readonly string[]).includes(stage) ? t(`swarmOut.home.stage.${stage}`) : stage);

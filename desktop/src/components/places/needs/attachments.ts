/** attachments — the files of one ToDo, asked for when it is opened. Not under the ToDos' own
 *  key: what is held there is lists of ToDos (useTodos.keepTodo).
 *
 * @exports attachmentsQuery */
import { todosService } from '../../../services/todos';
import { OVERLAY_STALE_MS } from '../../layout/overlayQueries';

export const attachmentsQuery = (todoId: string) => ({
  queryKey: ['overlay', 'todo-files', todoId] as const,
  queryFn: () => todosService.listAttachments(todoId),
  staleTime: OVERLAY_STALE_MS,
});

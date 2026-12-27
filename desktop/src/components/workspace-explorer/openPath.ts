/**
 * openPath — the path the file routes take for a file outside the workspace folder: one under
 * a linked project is `Projects/<name>/…`, which is allowed wherever the project is on the
 * disk; any other keeps its absolute path.
 *
 * @exports resolvePath, pathToOpen
 */
import api from '../../services/api';

/** null: it could not be asked. */
export async function resolvePath(absolute: string): Promise<string | null> {
  try {
    const { data } = await api.get<{ resolved_path: string }>('/workspace/file/resolve', { params: { path: absolute } });
    return data.resolved_path || absolute;
  } catch {
    return null;
  }
}

/** The absolute path when it could not be asked: the viewer says why it cannot be shown. */
export const pathToOpen = async (absolute: string): Promise<string> => (await resolvePath(absolute)) ?? absolute;

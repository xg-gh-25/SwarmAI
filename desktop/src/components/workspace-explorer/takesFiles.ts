/**
 * takesFiles — whether the app puts files of the computer into a folder of the workspace. Not
 * into a hidden one (`.context`, `.claude`, `.git`) nor under `Services`: what is in those steers
 * the app or is run by it (POST /workspace/upload refuses them too).
 *
 * @exports takesFiles
 */
export const takesFiles = (folder: string) => !!folder && !folder.split('/').some((p) => p.startsWith('.')) && folder.split('/')[0] !== 'Services';

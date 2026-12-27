/**
 * SaveConflict — a save was refused because the file on disk is not the one being edited.
 * Nothing was written; the editor asks the person which version stays.
 */
export class SaveConflict extends Error {
  /** The file is no longer at its path (deleted or moved), so there is no version to take. */
  readonly gone: boolean;
  constructor(gone: boolean) {
    super('changed_on_disk');
    this.name = 'SaveConflict';
    this.gone = gone;
  }
}

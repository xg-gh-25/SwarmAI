/**
 * readOnlyContext — whether the message being rendered is a read-only preview.
 *
 * AssistantMessageView provides it from its `readOnly` prop (History preview), so
 * leaf controls deep in the turn (FileChip, the Produced tiles) go inert without
 * the flag being threaded through every component in between. Default false: a
 * live chat. ChatPage provides it around a Hive tab that takes no message (its run is
 * accepted, or its machine closed): there the reply's next steps are not offered.
 *
 * @exports ReadOnlyContext
 */
import { createContext } from 'react';

export const ReadOnlyContext = createContext(false);

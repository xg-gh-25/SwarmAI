/** Generated App bindings. DO NOT EDIT.
 * Regenerate with `python backend/scripts/generate_app_registry.py`.
 */
export const BUILTIN_APP_BINDING_DIGEST = "18b37b3af3adb6d7cd44884bb415d0a6d3757295e6f8784bcbd727dd0240aa22" as const;

export const BUILTIN_APP_SURFACE_IMPORTS = {
  "pollinate/surface:gallery": () => import("../components/places/outputs/OutputsPage"),
} as const;

export const BUILTIN_APP_CLIENT_IMPORTS = {
  "pollinate/host-binding:frontend-client": () => import("../services/pollinate"),
} as const;

export type BuiltinAppSurface = keyof typeof BUILTIN_APP_SURFACE_IMPORTS;
export type BuiltinAppClient = keyof typeof BUILTIN_APP_CLIENT_IMPORTS;

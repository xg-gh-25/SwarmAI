/**
 * Property-Based Tests for Chat Constants
 *
 * **Feature: chat-constants**
 * **Validates: the exported constants' values**
 */

import { describe, it, expect } from 'vitest';
import * as fc from 'fast-check';
import {
  SYSTEM_COMMANDS,
} from './constants';

// ============== Property-Based Tests ==============

describe('Chat Constants - Property-Based Tests', () => {

  /**
   * Property 3: Constants Integrity
   * **Feature: chat-constants, Property 3: Constants Integrity**
   *
   * All exported constants SHALL have correct values and types.
   */
  describe('Feature: chat-constants, Property 3: Constants Integrity', () => {
    it('should have all required slash commands', () => {
      fc.assert(
        fc.property(fc.constant(null), () => {
          // Property: SYSTEM_COMMANDS SHALL contain expected commands
          const commandNames = SYSTEM_COMMANDS.map((c) => c.name);
          expect(commandNames).toContain('/clear');
          expect(commandNames).toContain('/compact');
          expect(commandNames.some((n) => n.startsWith('/plugin'))).toBe(false);
        }),
        { numRuns: 1 }
      );
    });

    it('should have all slash commands with descriptions', () => {
      fc.assert(
        fc.property(fc.constant(null), () => {
          // Property: Each slash command SHALL have a description
          for (const command of SYSTEM_COMMANDS) {
            expect(command.name.length).toBeGreaterThan(0);
            expect(command.descriptionKey?.length ?? 0).toBeGreaterThan(0);
          }
        }),
        { numRuns: 1 }
      );
    });

  });
});

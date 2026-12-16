/**
 * Property-Based Tests for Chat Constants
 *
 * **Feature: chat-constants**
 * **Validates: the exported constants' values**
 */

import { describe, it, expect } from 'vitest';
import * as fc from 'fast-check';
import {
  MS_PER_DAY,
  SYSTEM_COMMANDS,
  TIME_GROUP_LABEL_KEYS,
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
    it('should have correct MS_PER_DAY value', () => {
      fc.assert(
        fc.property(fc.constant(null), () => {
          // Property: MS_PER_DAY SHALL equal 24 * 60 * 60 * 1000
          expect(MS_PER_DAY).toBe(86400000);
          expect(MS_PER_DAY).toBe(24 * 60 * 60 * 1000);
        }),
        { numRuns: 1 }
      );
    });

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

    it('should have all time group label keys', () => {
      fc.assert(
        fc.property(fc.constant(null), () => {
          // Property: TIME_GROUP_LABEL_KEYS SHALL have all required groups
          expect(TIME_GROUP_LABEL_KEYS).toHaveProperty('today');
          expect(TIME_GROUP_LABEL_KEYS).toHaveProperty('yesterday');
          expect(TIME_GROUP_LABEL_KEYS).toHaveProperty('thisWeek');
          expect(TIME_GROUP_LABEL_KEYS).toHaveProperty('thisMonth');
          expect(TIME_GROUP_LABEL_KEYS).toHaveProperty('older');
        }),
        { numRuns: 1 }
      );
    });

  });
});

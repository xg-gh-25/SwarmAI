/**
 * Unit tests for the TSCC API service.
 *
 * Tests the TSCC service layer including:
 * - ``getSystemPromptMetadata`` URL construction and response mapping
 *
 * Testing methodology: unit tests with mocked axios API layer.
 */

import { describe, it, expect, vi, beforeEach } from 'vitest';

// Mock api module before importing the module under test
vi.mock('../api', () => ({
  default: {
    get: vi.fn(),
    post: vi.fn(),
  },
}));

import {
  getSystemPromptMetadata,
} from '../tscc';
import api from '../api';

// --- Sample snake_case backend responses ---

const sampleSystemPromptMetadata = {
  files: [
    { filename: 'SWARMAI.md', tokens: 500, truncated: false },
    { filename: 'IDENTITY.md', tokens: 200, truncated: false },
    { filename: 'TIMELINE.md', tokens: 1200, truncated: true },
  ],
  total_tokens: 1900,
  full_text: '# System Prompt\nHello world',
};

describe('TSCC Service - Unit Tests', () => {
  beforeEach(() => {
    vi.clearAllMocks();
  });

  // ---------------------------------------------------------------
  // getSystemPromptMetadata
  // ---------------------------------------------------------------
  describe('getSystemPromptMetadata', () => {
    it('should call GET with correct URL', async () => {
      vi.mocked(api.get).mockResolvedValue({ data: sampleSystemPromptMetadata });
      await getSystemPromptMetadata('session-123');
      expect(api.get).toHaveBeenCalledWith('/chat/session-123/system-prompt');
    });

    it('should convert snake_case to camelCase', async () => {
      vi.mocked(api.get).mockResolvedValue({ data: sampleSystemPromptMetadata });
      const result = await getSystemPromptMetadata('session-123');
      expect(result.totalTokens).toBe(1900);
      expect(result.fullText).toBe('# System Prompt\nHello world');
      expect(result.files).toHaveLength(3);
    });

    it('should map file metadata correctly', async () => {
      vi.mocked(api.get).mockResolvedValue({ data: sampleSystemPromptMetadata });
      const result = await getSystemPromptMetadata('session-123');
      expect(result.files[0]).toEqual({
        filename: 'SWARMAI.md', tokens: 500, truncated: false,
      });
      expect(result.files[2].truncated).toBe(true);
    });

    it('should handle empty files array', async () => {
      vi.mocked(api.get).mockResolvedValue({
        data: { files: [], total_tokens: 0, full_text: '' },
      });
      const result = await getSystemPromptMetadata('session-empty');
      expect(result.files).toEqual([]);
      expect(result.totalTokens).toBe(0);
      expect(result.fullText).toBe('');
    });
  });
});

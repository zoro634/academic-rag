import axios from 'axios';
import { ChatMessage, ChatResponse, DocumentListResponse, DocumentUploadResponse, HealthResponse } from '@/types';

const CUSTOM_URL_KEY = 'academic_rag_api_url';
const API_KEY = 'academic_rag_api_key';

// NEXT_PUBLIC_BACKEND_URL wins. Without it: your computer in development, the Render service in production.
const DEFAULT_URL =
  process.env.NEXT_PUBLIC_BACKEND_URL ||
  (process.env.NODE_ENV === 'development' ? 'http://localhost:8000' : 'https://academic-rag-backend-jxmv.onrender.com');

// A free Render service sleeps when nobody uses it and needs about a minute to wake up.
const http = axios.create({ timeout: 90_000 });
http.interceptors.request.use((config) => {
  config.baseURL = baseUrl();
  return config;
});

function getCustomBaseUrl(): string {
  return typeof window === 'undefined' ? '' : localStorage.getItem(CUSTOM_URL_KEY) || '';
}

function setCustomBaseUrl(url: string): void {
  const clean = url.trim().replace(/\/+$/, '');
  if (clean) localStorage.setItem(CUSTOM_URL_KEY, clean);
  else localStorage.removeItem(CUSTOM_URL_KEY);
}

const baseUrl = () => (getCustomBaseUrl() || DEFAULT_URL).replace(/\/+$/, '');
const ownApiKey = () => localStorage.getItem(API_KEY);

/** The message from the backend if there is one, otherwise a general one. */
export function errorMessage(error: unknown): string {
  if (axios.isAxiosError(error)) {
    const detail = error.response?.data?.detail;
    if (typeof detail === 'string') return detail;
    if (!error.response) return 'The server did not answer. It may be waking up, so try again in a minute.';
  }
  return 'Something went wrong. Please try again.';
}

const apiClient = {
  getCustomBaseUrl,
  setCustomBaseUrl,

  async checkHealth(): Promise<HealthResponse> {
    return (await http.get('/health')).data;
  },

  async listDocuments(sessionId: string): Promise<DocumentListResponse> {
    return (await http.get('/documents', { params: { session_id: sessionId } })).data;
  },

  async uploadDocument(file: File, sessionId: string, onProgress: (percent: number) => void): Promise<DocumentUploadResponse> {
    const form = new FormData();
    form.append('file', file);
    form.append('session_id', sessionId);
    const key = ownApiKey();
    if (key) form.append('api_key_override', key);
    const response = await http.post('/documents/upload', form, {
      timeout: 300_000, // indexing a long paper takes a while
      onUploadProgress: ({ loaded, total }) => total && onProgress(Math.round((loaded / total) * 100)),
    });
    return response.data;
  },

  async deleteDocument(documentId: string, sessionId: string): Promise<void> {
    await http.delete(`/documents/${documentId}`, { params: { session_id: sessionId } });
  },

  /** Opens a PDF at the cited page. The backend answers with a private link that works for ten minutes. */
  sourceUrl(documentId: string, sessionId: string, page?: number | null): string {
    return `${baseUrl()}/documents/${documentId}/file?session_id=${encodeURIComponent(sessionId)}${page ? `#page=${page}` : ''}`;
  },

  async askQuestion(input: { query: string; sessionId: string; documentIds: string[]; history: ChatMessage[] }): Promise<ChatResponse> {
    const response = await http.post('/chat/ask', {
      query: input.query,
      session_id: input.sessionId,
      document_ids: input.documentIds.length > 0 ? input.documentIds : null,
      api_key_override: ownApiKey(),
      history: input.history.map(({ role, content }) => ({ role, content: content.slice(0, 20_000) })),
    });
    return response.data;
  },

  async getSampleQuestions(): Promise<string[]> {
    return (await http.get('/chat/sample-questions')).data.questions;
  },
};

export default apiClient;

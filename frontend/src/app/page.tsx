'use client';

import React, { useState, useEffect, useCallback, useRef } from 'react';
import Navbar from '@/components/Navbar';
import Sidebar from '@/components/Sidebar';
import ChatArea from '@/components/ChatArea';
import FileUploadModal from '@/components/FileUploadModal';
import SettingsModal from '@/components/SettingsModal';
import apiClient, { errorMessage } from '@/lib/api';
import { DocumentMetadata, ChatMessage } from '@/types';

const SESSION_KEY = 'academic_rag_session_id';
const chatKey = (sessionId: string) => `academic_rag_chat_${sessionId}`;

// Whoever knows a session id can read its documents, so it must be impossible to guess.
function createSession(): string {
  const id = `session_${crypto.randomUUID()}`;
  localStorage.setItem(SESSION_KEY, id);
  return id;
}

function loadChat(sessionId: string): ChatMessage[] {
  try {
    return JSON.parse(localStorage.getItem(chatKey(sessionId)) || '[]');
  } catch {
    return [];
  }
}

export default function Home() {
  const [sessionId, setSessionId] = useState<string>(''); // empty until the browser has loaded it
  const [documents, setDocuments] = useState<DocumentMetadata[]>([]);
  const [selectedDocIds, setSelectedDocIds] = useState<string[]>([]);
  const [messages, setMessages] = useState<ChatMessage[]>([]);
  const [loadingChat, setLoadingChat] = useState<boolean>(false);
  const [loadingDocuments, setLoadingDocuments] = useState<boolean>(false);
  const [serverStatus, setServerStatus] = useState<'checking' | 'ok' | 'error'>('checking');
  const [geminiConfigured, setGeminiConfigured] = useState<boolean>(false);
  const [sampleQuestions, setSampleQuestions] = useState<string[]>([]);

  // Modals & layout
  const [uploadModalOpen, setUploadModalOpen] = useState<boolean>(false);
  const [settingsModalOpen, setSettingsModalOpen] = useState<boolean>(false);
  const [sidebarOpen, setSidebarOpen] = useState<boolean>(false);

  // Initialize session ID on client
  const activeSession = useRef('');
  const openSession = useCallback((id: string) => {
    activeSession.current = id;
    setSessionId(id);
    setMessages(loadChat(id));
  }, []);

  useEffect(() => {
    openSession(localStorage.getItem(SESSION_KEY) || createSession());
  }, [openSession]);

  // The conversation is kept in this browser only, so it survives a reload.
  const updateMessages = (id: string, change: (messages: ChatMessage[]) => ChatMessage[]) => {
    const next = change(loadChat(id));
    localStorage.setItem(chatKey(id), JSON.stringify(next));
    // The user may have started a new session while the answer was on its way.
    if (activeSession.current === id) setMessages(next);
  };

  // Check health and server readiness
  const checkHealth = useCallback(async () => {
    try {
      const data = await apiClient.checkHealth();
      setServerStatus('ok');
      const hasLocalKey = typeof window !== 'undefined' && !!localStorage.getItem('academic_rag_api_key');
      setGeminiConfigured(data.gemini_configured || hasLocalKey);
    } catch (err) {
      console.warn('Backend server connection check failed:', err);
      setServerStatus('error');
    }
  }, []);

  // Fetch documents for the current session
  const fetchDocuments = useCallback(async (currentSession: string) => {
    setLoadingDocuments(true);
    try {
      const res = await apiClient.listDocuments(currentSession);
      setDocuments(res.documents || []);
    } catch (err) {
      console.error('Failed to fetch documents for session:', err);
    } finally {
      setLoadingDocuments(false);
    }
  }, []);

  // Fetch sample questions
  const fetchSampleQuestions = useCallback(async () => {
    try {
      const questions = await apiClient.getSampleQuestions();
      setSampleQuestions(questions);
    } catch (err) {
      console.error('Failed to fetch sample questions:', err);
    }
  }, []);

  // Initial load and periodic health polling
  useEffect(() => {
    if (sessionId) {
      checkHealth();
      fetchDocuments(sessionId);
      fetchSampleQuestions();

      const interval = setInterval(checkHealth, 30000);
      return () => clearInterval(interval);
    }
  }, [sessionId, checkHealth, fetchDocuments, fetchSampleQuestions]);

  // Handle creating a new isolated session
  const handleNewSession = () => {
    setDocuments([]);
    setSelectedDocIds([]);
    openSession(createSession());
  };

  // Toggle document selection for scoped queries
  const handleToggleSelectDoc = (docId: string) => {
    setSelectedDocIds((prev) => {
      if (prev.includes(docId)) {
        return prev.filter((id) => id !== docId);
      } else {
        return [...prev, docId];
      }
    });
  };

  const handleSelectAllDocs = () => {
    setSelectedDocIds([]);
  };

  // Delete a document
  const handleDeleteDoc = async (documentId: string, filename: string) => {
    if (!window.confirm(`Are you sure you want to delete "${filename}" and its vector embeddings?`)) {
      return;
    }

    try {
      await apiClient.deleteDocument(documentId, sessionId);
      setDocuments((prev) => prev.filter((d) => d.document_id !== documentId));
      setSelectedDocIds((prev) => prev.filter((id) => id !== documentId));
    } catch (err: unknown) {
      alert(errorMessage(err));
    }
  };

  // Handle sending a question
  const handleSendMessage = async (queryText: string) => {
    if (!queryText.trim()) return;

    const session = sessionId;
    const time = () => new Date().toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' });
    // The last messages let the backend understand follow-up questions. Error messages are not part of the talk.
    const history = messages.filter((message) => message.modelUsed !== 'error').slice(-4);

    updateMessages(session, (prev) => [
      ...prev, { id: crypto.randomUUID(), role: 'user', content: queryText.trim(), timestamp: time() },
    ]);
    setLoadingChat(true);

    try {
      const response = await apiClient.askQuestion({ query: queryText.trim(), sessionId: session, documentIds: selectedDocIds, history });
      updateMessages(session, (prev) => [...prev, {
        id: crypto.randomUUID(), role: 'assistant', content: response.answer, citations: response.citations,
        isGrounded: response.is_grounded, modelUsed: response.model_used, searchedFor: response.searched_for, timestamp: time(),
      }]);
    } catch (err: unknown) {
      updateMessages(session, (prev) => [...prev, {
        id: crypto.randomUUID(), role: 'assistant', content: `**Error:** ${errorMessage(err)}`, modelUsed: 'error', timestamp: time(),
      }]);
    } finally {
      setLoadingChat(false);
    }
  };

  // Clear chat history
  const handleClearChat = () => {
    if (messages.length > 0 && window.confirm('Clear all conversation messages?')) {
      updateMessages(sessionId, () => []);
    }
  };

  // Handle successful upload
  const handleUploadSuccess = (newDoc: DocumentMetadata) => {
    setDocuments((prev) => [newDoc, ...prev.filter((d) => d.document_id !== newDoc.document_id)]);
    fetchDocuments(sessionId);
  };

  return (
    <div className="flex flex-col h-dvh overflow-hidden bg-slate-950 text-slate-100 font-sans selection:bg-indigo-500 selection:text-white">
      {/* Top Navigation */}
      <Navbar
        serverStatus={serverStatus}
        geminiConfigured={geminiConfigured}
        sessionId={sessionId}
        onNewSession={handleNewSession}
        onOpenSettings={() => setSettingsModalOpen(true)}
        onToggleSidebar={() => setSidebarOpen((prev) => !prev)}
        sidebarOpen={sidebarOpen}
      />

      {/* Main Workspace */}
      <div className="flex-1 min-h-0 flex overflow-hidden">
        {/* Document Sidebar */}
        <Sidebar
          documents={documents}
          selectedDocIds={selectedDocIds}
          onToggleSelectDoc={handleToggleSelectDoc}
          onSelectAllDocs={handleSelectAllDocs}
          onDeleteDoc={handleDeleteDoc}
          onOpenUpload={() => setUploadModalOpen(true)}
          loadingDocuments={loadingDocuments}
          sidebarOpen={sidebarOpen}
          onCloseSidebar={() => setSidebarOpen(false)}
          sessionId={sessionId}
        />

        {/* Chat Workspace */}
        <main className="flex-1 flex flex-col min-w-0 overflow-hidden">
          <ChatArea
            messages={messages}
            sessionId={sessionId}
            loading={loadingChat}
            onSendMessage={handleSendMessage}
            onClearChat={handleClearChat}
            onOpenUpload={() => setUploadModalOpen(true)}
            hasDocuments={documents.length > 0}
            sampleQuestions={sampleQuestions}
            selectedDocCount={selectedDocIds.length}
            totalDocCount={documents.length}
          />
        </main>
      </div>

      {/* Upload Modal */}
      {uploadModalOpen && ( // created anew each time, so it never shows the previous upload
        <FileUploadModal
          isOpen
          onClose={() => setUploadModalOpen(false)}
          sessionId={sessionId}
          onUploadSuccess={handleUploadSuccess}
        />
      )}

      {/* Settings Modal */}
      <SettingsModal
        isOpen={settingsModalOpen}
        onClose={() => setSettingsModalOpen(false)}
        onSettingsSaved={() => {
          checkHealth();
          fetchDocuments(sessionId);
        }}
      />
    </div>
  );
}

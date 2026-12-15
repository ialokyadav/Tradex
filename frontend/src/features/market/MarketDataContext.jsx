import React, { createContext, useCallback, useContext, useEffect, useMemo, useRef, useState } from 'react';

const MarketDataContext = createContext(null);
const API = import.meta.env.VITE_API_BASE || '';
import { chunkInstrumentKeys } from './marketDataUtils.js';

export function MarketDataProvider({ provider, user, children }) {
  const [worker, setWorker] = useState(null);
  const [connectionStatus, setConnectionStatus] = useState('CHECKING');
  const [ticks, setTicks] = useState({});
  const [error, setError] = useState('');
  const socketRef = useRef(null);
  const connectingRef = useRef(false);
  const pendingTicksRef = useRef({});
  const activeRef = useRef(true);

  useEffect(() => {
    activeRef.current = true;
    let pollTimer;
    let tickFlushTimer;
    let currentSocket = null;
    pendingTicksRef.current = {};
    const token = localStorage.getItem('tradex_token');

    setWorker(null);
    setTicks({});
    setError('');

    if (provider !== 'upstox') {
      setConnectionStatus('UNSUPPORTED_PROVIDER');
      return () => { activeRef.current = false; };
    }
    if (!user || !token) {
      setConnectionStatus('SIGN_IN_REQUIRED');
      return () => { activeRef.current = false; };
    }

    const connect = instruments => {
      if (!activeRef.current || socketRef.current || connectingRef.current || !instruments.length) return;
      connectingRef.current = true;
      const scheme = window.location.protocol === 'https:' ? 'wss:' : 'ws:';
      let socket;
      try {
        socket = new WebSocket(scheme + '//' + window.location.host + '/ws/market/');
      } catch (connectError) {
        connectingRef.current = false;
        setError(connectError.message || 'Unable to create market WebSocket.');
        setConnectionStatus('DISCONNECTED');
        return;
      }
      socketRef.current = socket;
      currentSocket = socket;
      socket.onopen = () => {
        connectingRef.current = false;
        if (!activeRef.current) return;
        setConnectionStatus('AUTHENTICATING');
        socket.send(JSON.stringify({ action: 'authenticate', token }));
      };
      socket.onmessage = event => {
        if (!activeRef.current) return;
        let message;
        try { message = JSON.parse(event.data); }
        catch { setError('Invalid market-stream message.'); return; }
        if (message.type === 'auth') {
          if (message.status !== 'AUTHENTICATED') {
            setError(message.detail || 'Market-stream authentication rejected.');
            setConnectionStatus('AUTH_FAILED');
            return;
          }
          const groups = chunkInstrumentKeys(instruments, 50);
          groups.forEach(group => socket.send(JSON.stringify({ action: 'subscribe', instruments: group })));
          setConnectionStatus('SUBSCRIBING');
          return;
        }
        if (message.type === 'subscription') {
          setConnectionStatus('SUBSCRIBED');
          return;
        }
        if (message.type === 'tick' && message.instrument_key) {
          pendingTicksRef.current[message.instrument_key] = message;
          setConnectionStatus('LIVE');
          return;
        }
        if (message.type === 'error') setError(message.detail || 'Market-stream request failed.');
      };
      socket.onerror = () => {
        if (activeRef.current) setError('Browser WebSocket failed. Check the ASGI server and local /ws proxy.');
      };
      socket.onclose = () => {
        if (socketRef.current === socket) socketRef.current = null;
        connectingRef.current = false;
        if (activeRef.current) setConnectionStatus('DISCONNECTED');
      };
    };

    const refreshStatus = async () => {
      try {
        const response = await fetch(API + '/api/market/stream/status/', { headers: { Authorization: 'Token ' + token } });
        const data = await response.json();
        if (!response.ok) throw new Error(data.detail || 'Unable to read market-stream status.');
        if (!activeRef.current) return;
        setWorker(data);
        const instruments = Array.isArray(data.instrument_keys) ? data.instrument_keys.filter(Boolean) : [];
        if (data.status === 'CONNECTED' && instruments.length) connect(instruments);
        else if (!socketRef.current && !connectingRef.current) setConnectionStatus(data.status || 'NOT_RUNNING');
      } catch (statusError) {
        if (activeRef.current) {
          setError(statusError.message || 'Market-stream status unavailable.');
          setConnectionStatus('STATUS_UNAVAILABLE');
        }
      }
    };

    refreshStatus();
    pollTimer = setInterval(refreshStatus, 5000);
    tickFlushTimer = setInterval(() => {
      const batch = pendingTicksRef.current;
      if (!Object.keys(batch).length) return;
      pendingTicksRef.current = {};
      setTicks(current => ({ ...current, ...batch }));
    }, 250);
    return () => {
      activeRef.current = false;
      if (pollTimer) clearInterval(pollTimer);
      if (tickFlushTimer) clearInterval(tickFlushTimer);
      pendingTicksRef.current = {};
      if (currentSocket) currentSocket.close(1000, 'Market data provider changed');
      if (socketRef.current) socketRef.current.close(1000, 'Market data provider changed');
      socketRef.current = null;
      connectingRef.current = false;
    };
  }, [provider, user]);

  const getTick = useCallback(instrumentKey => instrumentKey ? ticks[instrumentKey] || null : null, [ticks]);
  const value = useMemo(() => {
    const lastTickAt = worker?.last_tick_at ? new Date(worker.last_tick_at) : null;
    const tickAgeSeconds = lastTickAt && Number.isFinite(lastTickAt.getTime())
      ? Math.max(0, Math.floor((Date.now() - lastTickAt.getTime()) / 1000)) : null;
    return {
      provider,
      worker,
      status: connectionStatus,
      ticks,
      getTick,
      error,
      tickAgeSeconds,
      freshness: tickAgeSeconds == null ? 'NO TICK YET' : tickAgeSeconds <= 30 ? 'RECENT TICK' : 'STALE',
      isLive: connectionStatus === 'LIVE' && tickAgeSeconds != null && tickAgeSeconds <= 30,
    };
  }, [provider, worker, connectionStatus, ticks, getTick, error]);

  return <MarketDataContext.Provider value={value}>{children}</MarketDataContext.Provider>;
}

export function useMarketData() {
  const value = useContext(MarketDataContext);
  if (!value) throw new Error('useMarketData must be used inside MarketDataProvider.');
  return value;
}
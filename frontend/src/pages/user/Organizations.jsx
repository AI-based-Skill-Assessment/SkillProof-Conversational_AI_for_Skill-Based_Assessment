import { useState, useEffect, useCallback } from 'react';
import { useToast } from '../../components/common/Toast';
import { useAuth } from '../../core/auth/AuthContext';
import client from '../../core/api/client';
import Input from '../../components/common/Input';
import Button from '../../components/common/Button';
import { Card, CardHeader, CardTitle, CardBody } from '../../components/common/Card';

export default function Organizations() {
  const toast = useToast();
  const { user } = useAuth();
  const [searchQuery, setSearchQuery] = useState('');
  const [searchResults, setSearchResults] = useState([]);
  const [searching, setSearching] = useState(false);
  const [connections, setConnections] = useState([]);
  const [loading, setLoading] = useState(true);
  const [open, setOpen] = useState(false);          // search dropdown
  const [activeIdx, setActiveIdx] = useState(-1);   // highlighted dropdown row

  // Load candidate's real linkages from database
  const loadConnections = useCallback(async () => {
    try {
      setLoading(true);
      const res = await client.get('/auth/user/orgs/connections');
      setConnections(res.data || []);
    } catch (err) {
      console.warn('Failed to load DB connections:', err);
    } finally {
      setLoading(false);
    }
  }, []);

  // Load available accredited organisations for candidate to discover
  const loadDiscoverOrgs = useCallback(async (query = '') => {
    try {
      setSearching(true);
      const res = await client.get('/auth/orgs/search', { params: { q: query } });
      setSearchResults(res.data || []);
    } catch (err) {
      console.warn('Could not query organisations:', err);
    } finally {
      setSearching(false);
    }
  }, []);

  useEffect(() => {
    loadConnections();
    loadDiscoverOrgs('');
  }, [loadConnections, loadDiscoverOrgs]);

  // Live search handler
  function handleQueryChange(e) {
    const val = e.target.value;
    setSearchQuery(val);
    setOpen(true);
    setActiveIdx(-1);
    loadDiscoverOrgs(val);
  }

  function handleSearchSubmit(e) {
    e.preventDefault();
    loadDiscoverOrgs(searchQuery);
  }

  async function handleConnect(org) {
    const existing = connections.find(c => c.org_id === org.id || c.name === org.name);
    if (existing && existing.status !== 'rejected' && existing.status !== 'revoked') {
      toast.info('Already Requested', `You already have an active/pending connection request with ${org.name}.`);
      return;
    }

    try {
      const res = await client.post(`/auth/user/orgs/${org.id}/connect`);
      const updatedConnection = {
        id: res.data.id,
        org_id: org.id,
        name: org.name,
        org_type: org.org_type || 'college',
        status: res.data.status || 'pending',
        reports_shared: 0,
        connected_at: new Date().toISOString().split('T')[0],
      };
      setConnections(prev => [updatedConnection, ...prev.filter(c => c.org_id !== org.id && c.name !== org.name)]);
      toast.success('Connection Request Sent', `Submitted to ${org.name} for placement cell authorization.`);
    } catch (err) {
      toast.error('Connection Failed', err.response?.data?.detail || 'Could not send connection request.');
    }
  }

  // An institution with a pending or approved link is listed under "Your institutions",
  // so the search list only offers the ones you can still connect to.
  const isActive = (c) => c.status === 'pending' || c.status === 'approved';
  const linkedTo = (org) => connections.some(c => isActive(c) && (c.org_id === org.id || c.name === org.name));
  const available = searchResults.filter(org => !linkedTo(org));

  const ROW = {
    display: 'flex',
    justifyContent: 'space-between',
    alignItems: 'center',
    gap: 16,
    padding: '14px 18px',
    background: 'var(--surface-hover)',
    borderRadius: 'var(--radius-lg)',
  };
  const STATUS = {
    fontSize: 12,
    fontWeight: 600,
    padding: '4px 12px',
    borderRadius: 'var(--radius-md)',
    background: 'var(--surface)',
    color: 'var(--text-secondary)',
    textTransform: 'capitalize',
  };
  const DROP_NOTE = { color: 'var(--text-secondary)', fontSize: 13, padding: '12px' };
  const EMPTY = { color: 'var(--text-secondary)', fontSize: 13, textAlign: 'center', padding: '24px 0' };

  return (
    <div className="anim-fade-in" style={{ display: 'flex', flexDirection: 'column', gap: 24, width: '100%' }}>
      <div className="page-header">
        <h2 className="page-header__title">Organizations</h2>
        <p className="page-header__subtitle">Link your college or company so it can see the reports you share with it.</p>
      </div>

      {/* 1. Search, with a dropdown of institutions you can still connect to */}
      <Card style={{ width: '100%', overflow: 'visible', zIndex: 2 }}>
        <CardBody style={{ padding: '16px 20px' }}>
          <div style={{ fontSize: 14, fontWeight: 600, color: 'var(--text-primary)', marginBottom: 10 }}>
            Find an institution
          </div>
          <form
            onSubmit={handleSearchSubmit}
            style={{ position: 'relative', width: '100%' }}
            onBlur={(e) => { if (!e.currentTarget.contains(e.relatedTarget)) setOpen(false); }}
          >
            <Input
              id="org-search-q"
              placeholder="Search by college, university, or company name..."
              value={searchQuery}
              onChange={handleQueryChange}
              onFocus={() => setOpen(true)}
              onKeyDown={(e) => {
                if (e.key === 'ArrowDown') {
                  e.preventDefault();
                  setOpen(true);
                  setActiveIdx(i => Math.min(i + 1, available.length - 1));
                } else if (e.key === 'ArrowUp') {
                  e.preventDefault();
                  setActiveIdx(i => Math.max(i - 1, 0));
                } else if (e.key === 'Enter' && open && available[activeIdx]) {
                  e.preventDefault();
                  handleConnect(available[activeIdx]);
                  setOpen(false);
                } else if (e.key === 'Escape') {
                  setOpen(false);
                }
              }}
              autoComplete="off"
              role="combobox"
              aria-expanded={open}
              aria-controls="org-search-list"
              style={{ width: '100%' }}
            />

            {open && (
              <div
                id="org-search-list"
                role="listbox"
                // keep focus in the input while clicking inside the list
                onMouseDown={(e) => e.preventDefault()}
                style={{
                  position: 'absolute',
                  top: 'calc(100% + 6px)',
                  left: 0,
                  right: 0,
                  zIndex: 20,
                  maxHeight: 280,
                  overflowY: 'auto',
                  background: 'var(--surface-elevated)',
                  border: '1px solid var(--border)',
                  borderRadius: 'var(--radius-md)',
                  boxShadow: 'var(--shadow-lg)',
                  padding: 6,
                }}
              >
                {searching ? (
                  <div style={DROP_NOTE}>Searching...</div>
                ) : available.length === 0 ? (
                  <div style={DROP_NOTE}>
                    {searchQuery
                      ? 'No other institutions match your search.'
                      : searchResults.length > 0
                        ? 'You are already linked to every institution on SkillProof.'
                        : 'No institutions are available yet.'}
                  </div>
                ) : (
                  available.map((org, i) => (
                    <div
                      key={org.id}
                      role="option"
                      aria-selected={i === activeIdx}
                      onMouseEnter={() => setActiveIdx(i)}
                      style={{
                        display: 'flex',
                        justifyContent: 'space-between',
                        alignItems: 'center',
                        gap: 12,
                        padding: '10px 12px',
                        borderRadius: 'var(--radius-sm)',
                        background: i === activeIdx ? 'var(--surface-hover)' : 'transparent',
                      }}
                    >
                      <div>
                        <div style={{ fontWeight: 600, color: 'var(--text-primary)', fontSize: 14 }}>{org.name}</div>
                        <div style={{ fontSize: 12, color: 'var(--text-secondary)', textTransform: 'capitalize', marginTop: 2 }}>
                          {org.org_type || 'college'}{org.website ? ` · ${org.website}` : ''}
                        </div>
                      </div>
                      <Button size="sm" onClick={() => { handleConnect(org); setOpen(false); }} style={{ padding: '6px 16px' }}>
                        Connect
                      </Button>
                    </div>
                  ))
                )}
              </div>
            )}
          </form>
        </CardBody>
      </Card>

      {/* 2. Institutions you are linked to (or have asked to join) */}
      <Card style={{ width: '100%' }}>
        <CardHeader>
          <CardTitle>Your institutions ({connections.length})</CardTitle>
        </CardHeader>
        <CardBody style={{ display: 'flex', flexDirection: 'column', gap: 10, maxHeight: '335px', overflowY: 'auto' }}>
          {loading ? (
            <div style={EMPTY}>Loading...</div>
          ) : connections.length === 0 ? (
            <div style={EMPTY}>You are not linked to any institution yet. Use the search above to find yours.</div>
          ) : (
            connections.map(c => (
              <div key={c.id} style={ROW}>
                <div>
                  <div style={{ fontWeight: 600, color: 'var(--text-primary)', fontSize: 15 }}>{c.name}</div>
                  <div style={{ fontSize: 12, color: 'var(--text-secondary)', marginTop: 2 }}>
                    {c.connected_at ? `Requested on ${c.connected_at}` : 'Connected'} · {c.reports_shared} {c.reports_shared === 1 ? 'report' : 'reports'} shared
                  </div>
                </div>
                <span style={STATUS}>{c.status}</span>
              </div>
            ))
          )}
        </CardBody>
      </Card>
    </div>
  );
}

import React, { useState, useEffect, useCallback } from 'react';
import { useNavigate } from 'react-router-dom';
import { meetingApi } from '@/api/meeting';
import { format } from 'date-fns';
import { ChevronDown, Mic, Plus, Trash2, Loader2, Search } from 'lucide-react';
import UploadAudioModal from './components/UploadAudioModal';
import './MeetingListPage.css';
import Pagination from '@/components/common/Pagination';

const STATUS_MAP = {
    uploading: { label: '上传中', className: 'status-uploading' },
    transcribing: { label: '转录中', className: 'status-transcribing' },
    transcribed: { label: '已转录', className: 'status-transcribed' },
    summarizing: { label: '总结中', className: 'status-summarizing' },
    summarized: { label: '已总结', className: 'status-summarized' },
    archived: { label: '已归档', className: 'status-archived' },
    failed: { label: '失败', className: 'status-failed' },
};

const MEETING_TYPE_MAP = {
    morning: '早会',
    weekly: '周会',
    project: '项目会议',
    review: '复盘会议',
    brainstorm: '头脑风暴',
    other: '其他',
};

function formatDuration(seconds) {
    if (!seconds && seconds !== 0) return '-';
    const s = Math.floor(seconds);
    const hrs = Math.floor(s / 3600);
    const mins = Math.floor((s % 3600) / 60);
    const secs = s % 60;
    if (hrs > 0) {
        return `${String(hrs).padStart(2, '0')}:${String(mins).padStart(2, '0')}:${String(secs).padStart(2, '0')}`;
    }
    return `${String(mins).padStart(2, '0')}:${String(secs).padStart(2, '0')}`;
}

export default function MeetingListPage() {
    const navigate = useNavigate();
    const [meetings, setMeetings] = useState([]);
    const [expandedId, setExpandedId] = useState(null);
    const [total, setTotal] = useState(0);
    const [loading, setLoading] = useState(true);
    const [error, setError] = useState(null);
    const [showUploadModal, setShowUploadModal] = useState(false);
    const [filterType, setFilterType] = useState('');
    const [searchText, setSearchText] = useState('');
    const [searchInput, setSearchInput] = useState('');
    const [page, setPage] = useState(1);
    const pageSize = 20;

    const loadMeetings = useCallback(async () => {
        try {
            setLoading(true);
            const skip = (page - 1) * pageSize;
            const params = { skip, limit: pageSize };
            if (filterType) params.meeting_type = filterType;
            if (searchText) params.search = searchText;
            const response = await meetingApi.getMeetings(params);
            setMeetings(response.data?.items || []);
            setTotal(response.data?.total || 0);
            setError(null);
        } catch (err) {
            setError(err.message || '加载会议记录失败');
            console.error('Error loading meetings:', err);
        } finally {
            setLoading(false);
        }
    }, [page, filterType, searchText]);

    useEffect(() => {
        loadMeetings();
    }, [loadMeetings]);

    const handleDelete = async (e, id) => {
        e.stopPropagation();
        if (!window.confirm('确定要删除该会议记录吗？此操作不可恢复。')) return;
        try {
            await meetingApi.deleteMeeting(id);
            loadMeetings();
        } catch (err) {
            alert(err.message || '删除失败');
        }
    };

    const handleRowClick = (id) => {
        navigate(`/meeting/${id}`);
    };

    const getStatusInfo = (status) => {
        return STATUS_MAP[status] || { label: status, className: 'status-unknown' };
    };

    if (loading && meetings.length === 0) {
        return (
            <div className="meeting-list-container">
                <div className="loading-center"><Loader2 className="spin" size={24} /> 加载中...</div>
            </div>
        );
    }

    if (error) {
        return (
            <div className="meeting-list-container">
                <div className="error-message">错误: {error}</div>
            </div>
        );
    }

    return (
        <div className="meeting-list-container">
            <div className="meeting-header">
                <div>
                    <h1>会议记录</h1>
                    <p className="meeting-subtitle">管理会议音频、转录文本与 AI 会议纪要</p>
                </div>
                <div className="meeting-header-actions">
                    <div className="search-box">
                        <Search size={16} className="search-icon" />
                        <input
                            type="text"
                            className="search-input"
                            placeholder="搜索标题或参会人..."
                            value={searchInput}
                            onChange={(e) => setSearchInput(e.target.value)}
                            onKeyDown={(e) => {
                                if (e.key === 'Enter') {
                                    setSearchText(searchInput);
                                    setPage(1);
                                }
                            }}
                        />
                    </div>
                    <select
                        className="type-filter-select"
                        value={filterType}
                        onChange={(e) => { setFilterType(e.target.value); setPage(1); }}
                    >
                        <option value="">全部类型</option>
                        {Object.entries(MEETING_TYPE_MAP).map(([value, label]) => (
                            <option key={value} value={value}>{label}</option>
                        ))}
                    </select>
                    <button className="btn btn-primary upload-btn" onClick={() => setShowUploadModal(true)}>
                        <Plus size={18} /> 创建会议
                    </button>
                </div>
            </div>

            {meetings.length === 0 ? (
                <div className="empty-state">
                    <Mic size={48} color="#cbd5e0" />
                    <h3>暂无会议记录</h3>
                    <p>点击右上角的"创建会议"按钮来创建第一条会议记录。</p>
                </div>
            ) : (
                <>
                    <div className="meeting-table-wrapper" tabIndex={0} role="region" aria-label="会议列表，可横向滚动">
                        <table className="meeting-table">
                            <colgroup>
                                <col style={{ width: 92 }} />
                                <col />
                                <col style={{ width: 116 }} />
                                <col style={{ width: 96 }} />
                                <col style={{ width: 94 }} />
                                <col style={{ width: 82 }} />
                                <col style={{ width: 124 }} />
                                <col style={{ width: 166 }} />
                                <col style={{ width: 64 }} />
                            </colgroup>
                            <thead>
                                <tr>
                                    <th>ID</th>
                                    <th>会议标题</th>
                                    <th>会议日期</th>
                                    <th>类型</th>
                                    <th>状态</th>
                                    <th>时长</th>
                                    <th>创建人</th>
                                    <th>创建时间</th>
                                    <th>操作</th>
                                </tr>
                            </thead>
                            <tbody>
                                {meetings.map((meeting) => {
                                    const expanded = expandedId === meeting.id;
                                    const statusInfo = getStatusInfo(meeting.status);
                                    return (
                                        <tr key={meeting.id} onClick={() => { if (window.getSelection().toString()) return; handleRowClick(meeting.id); }} className="meeting-row">
                                            <td className="col-id" title={meeting.id} onClick={(e) => e.stopPropagation()}>
                                                {meeting.id?.substring(0, 8)}
                                            </td>
                                            <td className="col-title">
                                                <div className="meeting-title-cell">
                                                    <Mic size={16} className="title-icon" />
                                                    <div className={expanded ? 'meeting-preview expanded' : 'meeting-preview'}>
                                                        <span title={meeting.title}>{meeting.title}</span>
                                                        {meeting.attendees && meeting.attendees.length > 0 && (
                                                            <div className="meeting-attendees-sub" title={meeting.attendees.join('、')}>
                                                                {meeting.attendees.join('、')}
                                                            </div>
                                                        )}
                                                    </div>
                                                    <button type="button" className="meeting-expand"
                                                        aria-expanded={expanded}
                                                        aria-label={expanded ? '收起会议标题和参会人' : '展开会议标题和参会人'}
                                                        onClick={e => {
                                                            e.stopPropagation();
                                                            setExpandedId(expanded ? null : meeting.id);
                                                        }}>
                                                        <ChevronDown size={16} />
                                                    </button>
                                                </div>
                                            </td>
                                            <td className="col-date">
                                                {meeting.meeting_date || '-'}
                                            </td>
                                            <td className="col-type">
                                                <span className="meeting-type-badge">
                                                    {MEETING_TYPE_MAP[meeting.meeting_type] || meeting.meeting_type || '早会'}
                                                </span>
                                            </td>
                                            <td>
                                                <span className={`meeting-status-badge ${statusInfo.className}`}>
                                                    {statusInfo.label}
                                                </span>
                                            </td>
                                            <td className="col-duration">{formatDuration(meeting.duration_seconds)}</td>
                                            <td className="col-creator" title={meeting.creator_name || meeting.creator_id}>{meeting.creator_name || meeting.creator_id || '-'}</td>
                                            <td className="col-time">
                                                {meeting.created_at
                                                    ? format(new Date(meeting.created_at), 'yyyy-MM-dd HH:mm')
                                                    : '-'}
                                            </td>
                                            <td className="col-actions">
                                                <button
                                                    className="btn-delete-icon"
                                                    onClick={(e) => handleDelete(e, meeting.id)}
                                                    title="删除"
                                                >
                                                    <Trash2 size={16} />
                                                </button>
                                            </td>
                                        </tr>
                                    );
                                })}
                            </tbody>
                        </table>
                    </div>

                    <Pagination page={page} pageSize={pageSize} total={total} onChange={setPage} loading={loading} />
                </>
            )}

            {showUploadModal && (
                <UploadAudioModal
                    onClose={() => setShowUploadModal(false)}
                    onSuccess={(data) => {
                        setShowUploadModal(false);
                        if (data?.id) {
                            navigate(`/meeting/${data.id}`);
                        } else {
                            loadMeetings();
                        }
                    }}
                />
            )}
        </div>
    );
}

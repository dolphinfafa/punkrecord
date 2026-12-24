import client from './client';
import { API_BASE_URL } from '@/utils/appPaths';
import axios from 'axios';

export const todoApi = {
    // Create todo
    create: (data) => client.post('/todo', data),

    // Get my todo list
    list: (params) => client.get('/todo/my', { params }),

    // Get team todos (manager view)
    listTeam: (params) => client.get('/todo/team', { params }),

    // Sidebar badge counts: { my_active, team_pending_review }
    badgeCounts: () => client.get('/todo/badge-counts'),

    // Get single todo
    get: (id) => client.get(`/todo/${id}`),

    // Update todo
    update: (id, data) => client.patch(`/todo/${id}`, data),
    uploadImage: (id, file) => {
        const formData = new FormData();
        formData.append('file', file);
        return client.post(`/todo/${id}/images`, formData, {
            headers: { 'Content-Type': 'multipart/form-data' }
        });
    },
    downloadImage: (id, imageId) => {
        const token = localStorage.getItem('token');
        const headers = token ? { Authorization: `Bearer ${token}` } : {};
        return axios.get(`${API_BASE_URL}/todo/${id}/images/${imageId}/download`, {
            responseType: 'blob',
            withCredentials: true,
            headers,
        });
    },
    deleteImage: (id, imageId) => client.delete(`/todo/${id}/images/${imageId}`),

    // Start todo (Open -> In Progress)
    start: (id) => client.post(`/todo/${id}/start`),

    // Employee submits task as complete → pending_review
    submit: (id) => client.post(`/todo/${id}/submit`),

    // Manager approves → done
    approve: (id, comment) => client.post(`/todo/${id}/approve`, { comment }),

    // Manager rejects → open with comment
    reject: (id, comment) => client.post(`/todo/${id}/reject`, { comment }),

    // Block todo
    block: (id, reason) => client.post(`/todo/${id}/block`, null, { params: { blocked_reason: reason } }),

    // Dismiss todo
    dismiss: (id, reason) => client.post(`/todo/${id}/dismiss`, null, { params: { dismiss_reason: reason } }),

    // Legacy mark done (now goes to pending_review)
    markDone: (id) => client.post(`/todo/${id}/done`),
    // Generic status update for DnD (Backward transitions)
    updateStatus: (id, status, comment) => client.post(`/todo/${id}/status`, { status, comment }),

    // Leave requests
    createLeave: (data) => client.post('/todo/leaves', data),
    listMyLeaves: (params) => client.get('/todo/leaves/my', { params }),
    listTeamPendingLeaves: () => client.get('/todo/leaves/team/pending'),
    approveLeave: (leaveId) => client.post(`/todo/leaves/${leaveId}/approve`),
    rejectLeave: (leaveId, comment) => client.post(`/todo/leaves/${leaveId}/reject`, { comment }),
};

// A stale approval dialog can submit after another reviewer has finished.
export async function reviewLeave(leaveId, action, comment) {
    try {
        if (action === 'approve') await todoApi.approveLeave(leaveId);
        else await todoApi.rejectLeave(leaveId, comment);
        return '';
    } catch (err) {
        if (err.response?.status !== 409) throw err;
        return err.response.data?.message || '该请假申请已处理，无需重复审批';
    }
}

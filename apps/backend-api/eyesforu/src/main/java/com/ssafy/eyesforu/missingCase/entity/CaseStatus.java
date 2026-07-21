package com.ssafy.eyesforu.missingCase.entity;

public enum CaseStatus {
    RECEIVED,
    SEARCHING,
    CANDIDATE_FOUND,
    FIELD_SEARCH,
    CLOSED;

    /**
     * 일반 상태 변경 API에서 허용되는 전이만 검사한다.
     * CLOSED 전이는 별도의 사건 종료 처리로 수행한다.
     */
    public boolean canTransitionTo(CaseStatus next) {
        if (next == null || next == CLOSED) {
            return false;
        }

        return switch (this) {
            case RECEIVED -> next == SEARCHING;
            case SEARCHING -> next == CANDIDATE_FOUND;
            case CANDIDATE_FOUND -> next == SEARCHING || next == FIELD_SEARCH;
            case FIELD_SEARCH -> next == SEARCHING;
            case CLOSED -> false;
        };
    }
}

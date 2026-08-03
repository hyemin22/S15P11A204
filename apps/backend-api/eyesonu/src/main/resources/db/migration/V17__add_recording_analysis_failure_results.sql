ALTER TABLE `recording_analysis_results`
    DROP INDEX `uk_recording_analysis_results_job`,
    ADD COLUMN `attempt` INT NOT NULL DEFAULT 1 AFTER `job_id`,
    ADD COLUMN `status` VARCHAR(20) NOT NULL DEFAULT 'SUCCEEDED' AFTER `payload_hash`,
    ADD COLUMN `error_code` VARCHAR(100) NULL AFTER `candidate_count`,
    ADD COLUMN `error_message` VARCHAR(1000) NULL AFTER `error_code`,
    ADD UNIQUE KEY `uk_recording_analysis_results_job_attempt` (`job_id`, `attempt`),
    ADD CONSTRAINT `ck_recording_analysis_results_attempt` CHECK (`attempt` > 0),
    ADD CONSTRAINT `ck_recording_analysis_results_status`
        CHECK (`status` IN ('SUCCEEDED', 'FAILED')),
    ADD CONSTRAINT `ck_recording_analysis_results_content` CHECK (
        (`status` = 'SUCCEEDED' AND `error_code` IS NULL AND `error_message` IS NULL)
        OR
        (`status` = 'FAILED' AND `candidate_count` = 0 AND `error_code` IS NOT NULL)
    );

CREATE TABLE `recording_analysis_results` (
    `id` BIGINT NOT NULL AUTO_INCREMENT,
    `job_id` BIGINT NOT NULL,
    `result_id` VARCHAR(255) COLLATE utf8mb4_bin NOT NULL,
    `payload_hash` CHAR(64) COLLATE utf8mb4_bin NOT NULL,
    `candidate_count` INT UNSIGNED NOT NULL,
    `received_at` DATETIME(6) NOT NULL DEFAULT (UTC_TIMESTAMP(6)),
    PRIMARY KEY (`id`),
    UNIQUE KEY `uk_recording_analysis_results_job` (`job_id`),
    UNIQUE KEY `uk_recording_analysis_results_result_id` (`result_id`),
    CONSTRAINT `fk_recording_analysis_results_job`
        FOREIGN KEY (`job_id`) REFERENCES `analysis_jobs` (`id`)
        ON DELETE RESTRICT
        ON UPDATE RESTRICT
);

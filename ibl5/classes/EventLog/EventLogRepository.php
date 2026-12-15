<?php

declare(strict_types=1);

namespace EventLog;

/**
 * Writes product-analytics request rows to ibl_events.
 *
 * One capped INSERT per request, run from the shutdown flush after the
 * response is sent (see EventLogger). The statement carries its own
 * max_statement_time so a stalled shared DB host cannot hold the PHP worker
 * for the session default. Failures throw; the caller (EventLogger::flush)
 * catches and never rethrows. All string fields are pre-truncated by the
 * caller to the column widths in migration 154 so an over-length client header
 * cannot error the prepared statement.
 */
class EventLogRepository extends \Database\BaseMysqliRepository
{
    /** Per-statement cap for the INSERT, in seconds (MariaDB SET STATEMENT). */
    public const STATEMENT_TIMEOUT_SECONDS = 1;

    /**
     * Insert one complete request event, including outcome. Nullable fields
     * accept null, which mysqli's bind_param sends as SQL NULL.
     *
     * @param int|null $httpStatus Response code, already range-validated by the caller.
     * @param string|null $action Domain event literal, already truncated by the caller.
     * @return int Affected rows (1 on success).
     */
    public function insert(PendingEvent $event, ?int $httpStatus, ?string $action): int
    {
        $sql = 'SET STATEMENT max_statement_time=' . self::STATEMENT_TIMEOUT_SECONDS . ' FOR '
             . 'INSERT INTO `ibl_events` '
             . '(request_uri, route_name, http_method, username, team_id, referer, user_agent, session_id, traffic_class, http_status, action, created_at) '
             . 'VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, FROM_UNIXTIME(?))';

        // Type string, one char per placeholder in order (12 chars, 12 params):
        //   request_uri s | route_name s | http_method s | username s
        //   team_id i | referer s | user_agent s | session_id s | traffic_class s
        //   http_status i | action s | created_at (unix seconds) i
        return $this->execute(
            $sql,
            'ssssissssisi',
            $event->requestUri,
            $event->routeName,
            $event->httpMethod,
            $event->username,
            $event->teamId,
            $event->referer,
            $event->userAgent,
            $event->sessionId,
            $event->trafficClass,
            $httpStatus,
            $action,
            $event->requestTime
        );
    }
}

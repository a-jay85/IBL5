<?php

declare(strict_types=1);

namespace Tests\DatabaseIntegration\EventLog;

use EventLog\EventLogRepository;
use EventLog\PendingEvent;
use PHPUnit\Framework\Attributes\Group;
use Tests\DatabaseIntegration\DatabaseTestCase;

#[Group('database')]
final class EventLogRepositoryDbTest extends DatabaseTestCase
{
    private const REQUEST_TIME = 1_700_000_000;

    private EventLogRepository $repo;

    protected function setUp(): void
    {
        parent::setUp();
        $this->repo = new EventLogRepository($this->db);
    }

    public function testInsertWritesFullyPopulatedRow(): void
    {
        $affected = $this->repo->insert(
            new PendingEvent(
                'SENTINEL_URI',
                'SENTINEL_ROUTE',
                'GET',
                'SENTINEL_USER',
                1,
                'SENTINEL_REFERER',
                'SENTINEL_UA',
                'SENTINEL_SESSION',
                'SENTINEL_CLASS',
                self::REQUEST_TIME
            ),
            null,
            null
        );

        self::assertSame(1, $affected);
        $id = $this->db->insert_id;
        self::assertGreaterThan(0, $id);

        $stmt = $this->db->prepare(
            'SELECT request_uri, route_name, http_method, username, team_id, referer, user_agent, session_id, traffic_class'
            . ' FROM `ibl_events` WHERE id = ?'
        );
        self::assertNotFalse($stmt);
        $stmt->bind_param('i', $id);
        $stmt->execute();
        $row = $stmt->get_result()->fetch_assoc();
        $stmt->close();

        self::assertNotNull($row);
        self::assertSame('SENTINEL_URI', $row['request_uri']);
        self::assertSame('SENTINEL_ROUTE', $row['route_name']);
        self::assertSame('GET', $row['http_method']);
        self::assertSame('SENTINEL_USER', $row['username']);
        self::assertSame(1, $row['team_id']);
        self::assertSame('SENTINEL_REFERER', $row['referer']);
        self::assertSame('SENTINEL_UA', $row['user_agent']);
        self::assertSame('SENTINEL_SESSION', $row['session_id']);
        self::assertSame('SENTINEL_CLASS', $row['traffic_class']);
    }

    public function testInsertNullableColumnsStoreSqlNull(): void
    {
        $affected = $this->repo->insert(
            new PendingEvent(
                '/ibl5/index.php',
                null,
                'GET',
                null,
                null,
                null,
                null,
                null,
                null,
                self::REQUEST_TIME
            ),
            null,
            null
        );

        self::assertSame(1, $affected);
        $id = $this->db->insert_id;
        self::assertGreaterThan(0, $id);

        $stmt = $this->db->prepare(
            'SELECT route_name, username, team_id, referer, user_agent, session_id, traffic_class'
            . ' FROM `ibl_events` ORDER BY id DESC LIMIT 1'
        );
        self::assertNotFalse($stmt);
        $stmt->execute();
        $row = $stmt->get_result()->fetch_assoc();
        $stmt->close();

        self::assertNotNull($row);
        self::assertNull($row['route_name']);
        self::assertNull($row['username']);
        self::assertNull($row['team_id']);
        self::assertNull($row['referer']);
        self::assertNull($row['user_agent']);
        self::assertNull($row['session_id']);
        self::assertNull($row['traffic_class']);
    }

    public function testInsertIsParameterizedAdversarialInputStoredVerbatim(): void
    {
        $adversarialUri = "/x'; DROP TABLE ibl_events;--";
        $adversarialRoute = "a')--";
        $adversarialUa = "Mozilla')/**/";

        $affected = $this->repo->insert(
            new PendingEvent(
                $adversarialUri,
                $adversarialRoute,
                'GET',
                null,
                null,
                null,
                $adversarialUa,
                null,
                null,
                self::REQUEST_TIME
            ),
            null,
            null
        );

        self::assertSame(1, $affected);
        $id = $this->db->insert_id;
        self::assertGreaterThan(0, $id);

        // Table must still exist (no injection succeeded).
        $result = $this->db->query('SELECT 1 FROM `ibl_events` LIMIT 1');
        self::assertNotFalse($result, 'ibl_events table must still exist after adversarial insert');

        // Stored values must match input byte-for-byte.
        $stmt = $this->db->prepare(
            'SELECT request_uri, route_name, user_agent FROM `ibl_events` ORDER BY id DESC LIMIT 1'
        );
        self::assertNotFalse($stmt);
        $stmt->execute();
        $row = $stmt->get_result()->fetch_assoc();
        $stmt->close();

        self::assertNotNull($row);
        self::assertSame($adversarialUri, $row['request_uri']);
        self::assertSame($adversarialRoute, $row['route_name']);
        self::assertSame($adversarialUa, $row['user_agent']);
    }

    public function testInsertWritesRetrievableRow(): void
    {
        $affected = $this->repo->insert(
            new PendingEvent(
                '/ibl5/check-id.php',
                'check_id',
                'GET',
                'testgm',
                1,
                null,
                'TestUA/1.0',
                null,
                null,
                self::REQUEST_TIME
            ),
            null,
            null
        );

        self::assertSame(1, $affected);
        $id = $this->db->insert_id;
        self::assertGreaterThan(0, $id);

        $stmt = $this->db->prepare('SELECT * FROM `ibl_events` WHERE id = ?');
        self::assertNotFalse($stmt);
        $stmt->bind_param('i', $id);
        $stmt->execute();
        $row = $stmt->get_result()->fetch_assoc();
        $stmt->close();

        self::assertNotNull($row, "Row with id=$id must exist");
        self::assertSame('/ibl5/check-id.php', $row['request_uri']);
        self::assertSame('check_id', $row['route_name']);
    }

    public function testInsertStoresStatusActionAndRequestStartAsCreatedAt(): void
    {
        $affected = $this->repo->insert(
            new PendingEvent(
                '/ibl5/trade.php',
                'trading',
                'POST',
                'testgm',
                1,
                null,
                'TestUA/1.0',
                null,
                null,
                self::REQUEST_TIME
            ),
            404,
            'trade_submitted'
        );
        self::assertSame(1, $affected);
        $id = $this->db->insert_id;

        $stmt = $this->db->prepare(
            'SELECT request_uri, route_name, http_method, username, team_id, user_agent, http_status, action,'
            . ' UNIX_TIMESTAMP(created_at) AS created_ts'
            . ' FROM `ibl_events` WHERE id = ?'
        );
        self::assertNotFalse($stmt);
        $stmt->bind_param('i', $id);
        $stmt->execute();
        $row = $stmt->get_result()->fetch_assoc();
        $stmt->close();

        self::assertNotNull($row);
        self::assertSame(404, $row['http_status']);
        self::assertSame('trade_submitted', $row['action']);
        self::assertSame(self::REQUEST_TIME, (int) $row['created_ts']);
        self::assertSame('/ibl5/trade.php', $row['request_uri']);
        self::assertSame('trading', $row['route_name']);
        self::assertSame('POST', $row['http_method']);
        self::assertSame('testgm', $row['username']);
        self::assertSame(1, $row['team_id']);
        self::assertSame('TestUA/1.0', $row['user_agent']);
    }

    public function testInsertNullStatusAndActionStoreSqlNull(): void
    {
        $affected = $this->repo->insert(
            new PendingEvent('/ibl5/page.php', 'page', 'GET', null, null, null, null, null, null, self::REQUEST_TIME),
            null,
            null
        );
        self::assertSame(1, $affected);
        $id = $this->db->insert_id;

        $stmt = $this->db->prepare('SELECT http_status, action FROM `ibl_events` WHERE id = ?');
        self::assertNotFalse($stmt);
        $stmt->bind_param('i', $id);
        $stmt->execute();
        $row = $stmt->get_result()->fetch_assoc();
        $stmt->close();

        self::assertNotNull($row);
        self::assertNull($row['http_status']);
        self::assertNull($row['action']);
    }
}

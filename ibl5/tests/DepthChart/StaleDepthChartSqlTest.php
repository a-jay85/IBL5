<?php

declare(strict_types=1);

namespace Tests\DepthChart;

use DepthChart\StaleDepthChartSql;
use EngineBundle\EngineBundleRepository;
use PHPUnit\Framework\TestCase;
use PlrParser\PlrDepthChartSelector;
use Tests\PlrParser\JsbExportFixtures;

class StaleDepthChartSqlTest extends TestCase
{
    public function testDeclaresConstantsOnly(): void
    {
        $ref = new \ReflectionClass(StaleDepthChartSql::class);

        $this->assertTrue($ref->isFinal());
        $this->assertSame([], $ref->getProperties());
        $this->assertSame([], $ref->getMethods());
    }

    public function testMaskedColumnsCoverEveryUnsubmittedDcField(): void
    {
        $row = JsbExportFixtures::chartRow(1, 4);
        $unsubmitted = (new \ReflectionMethod(PlrDepthChartSelector::class, 'unsubmitted'))->invoke(null, $row);
        $this->assertIsArray($unsubmitted);

        $expectedKeys = array_values(array_filter(
            array_keys($unsubmitted),
            static fn (int|string $key): bool => str_starts_with((string) $key, 'dc_') && $key !== 'dc_teamid'
        ));

        preg_match_all('/ AS (dc_[a-z_]+)/', StaleDepthChartSql::MASKED_DC_COLUMNS, $matches);

        $this->assertSame($expectedKeys, $matches[1]);
    }

    public function testStaleValuesMatchPlrDepthChartSelectorUnsubmitted(): void
    {
        $row = JsbExportFixtures::chartRow(1, 4);
        $unsubmitted = (new \ReflectionMethod(PlrDepthChartSelector::class, 'unsubmitted'))->invoke(null, $row);
        $this->assertIsArray($unsubmitted);

        $expectedKeys = array_values(array_filter(
            array_keys($unsubmitted),
            static fn (int|string $key): bool => str_starts_with((string) $key, 'dc_') && $key !== 'dc_teamid'
        ));
        $mapKeys = array_keys(StaleDepthChartSql::STALE_DC_VALUES);
        sort($expectedKeys);
        sort($mapKeys);
        $this->assertSame($expectedKeys, $mapKeys);

        foreach (StaleDepthChartSql::STALE_DC_VALUES as $key => $value) {
            $this->assertSame($unsubmitted[$key], $value, $key);
        }
    }

    public function testMaskedColumnsReadEveryStaleValueFromTheMap(): void
    {
        foreach (StaleDepthChartSql::STALE_DC_VALUES as $field => $value) {
            $this->assertStringContainsString(
                ' THEN ' . $value . ' ELSE p.' . $field . ' END AS SIGNED) AS ' . $field,
                StaleDepthChartSql::MASKED_DC_COLUMNS,
                $field
            );
        }
    }

    public function testEngineBundleRepositoryKeepsNoStaleValueCopy(): void
    {
        $this->assertFalse((new \ReflectionClass(EngineBundleRepository::class))->hasConstant('STALE_DC_VALUES'));
    }
}

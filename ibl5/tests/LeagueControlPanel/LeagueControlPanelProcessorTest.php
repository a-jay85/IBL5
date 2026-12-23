<?php

declare(strict_types=1);

namespace Tests\LeagueControlPanel;

use League\LeagueContext;
use LeagueControlPanel\Contracts\LeagueControlPanelAwardGenerationServiceInterface;
use LeagueControlPanel\Contracts\LeagueControlPanelRepositoryInterface;
use LeagueControlPanel\LeagueControlPanelProcessor;
use Maintenance\Contracts\MaintenanceRepositoryInterface;
use Logging\LoggerFactory;
use Monolog\Handler\TestHandler;
use PHPUnit\Framework\Attributes\DataProvider;
use PHPUnit\Framework\TestCase;

/**
 * @covers \LeagueControlPanel\LeagueControlPanelProcessor
 */
class LeagueControlPanelProcessorTest extends TestCase
{
    private static string $tempRoot;

    public static function setUpBeforeClass(): void
    {
        if (!defined('IBL5_ROOT')) {
            $dir = sys_get_temp_dir() . '/lcp_processor_test_' . uniqid();
            mkdir($dir);
            define('IBL5_ROOT', $dir);
        }
        self::$tempRoot = (string) constant('IBL5_ROOT');
    }

    protected function tearDown(): void
    {
        $htm = self::$tempRoot . '/ibl/IBL/Leaders.htm';
        if (file_exists($htm)) {
            unlink($htm);
        }
        LoggerFactory::reset();
    }

    public function testDispatchUnknownActionReturnsFailure(): void
    {
        $processor = $this->createProcessorWithStub();

        $result = $processor->dispatch('nonexistent_action', []);

        $this->assertFalse($result['success']);
        $this->assertStringContainsString('Unknown action', $result['message']);
    }

    // --- Set Season Phase ---

    public function testSetSeasonPhaseMissingValue(): void
    {
        $processor = $this->createProcessorWithStub();

        $result = $processor->dispatch('set_season_phase', []);

        $this->assertFalse($result['success']);
        $this->assertStringContainsString('Invalid season phase', $result['message']);
    }

    public function testSetSeasonPhaseInvalidValue(): void
    {
        $processor = $this->createProcessorWithStub();

        $result = $processor->dispatch('set_season_phase', ['SeasonPhase' => 'InvalidPhase']);

        $this->assertFalse($result['success']);
    }

    public function testSetSeasonPhaseValidValue(): void
    {
        $mock = $this->createMock(LeagueControlPanelRepositoryInterface::class);
        $mock->expects($this->once())
            ->method('setSeasonPhase')
            ->with('Regular Season');

        $processor = new LeagueControlPanelProcessor($mock, self::createStub(LeagueControlPanelAwardGenerationServiceInterface::class));
        $result = $processor->dispatch('set_season_phase', ['SeasonPhase' => 'Regular Season']);

        $this->assertTrue($result['success']);
        $this->assertStringContainsString('Regular Season', $result['message']);
    }

    // --- Set Sim Length ---

    public function testSimLengthNonNumeric(): void
    {
        $processor = $this->createProcessorWithStub();

        $result = $processor->dispatch('set_sim_length', ['SimLengthInDays' => 'abc']);

        $this->assertFalse($result['success']);
        $this->assertStringContainsString('number', $result['message']);
    }

    public function testSimLengthBelowMin(): void
    {
        $processor = $this->createProcessorWithStub();

        $result = $processor->dispatch('set_sim_length', ['SimLengthInDays' => '0']);

        $this->assertFalse($result['success']);
        $this->assertStringContainsString('between', $result['message']);
    }

    public function testSimLengthAboveMax(): void
    {
        $processor = $this->createProcessorWithStub();

        $result = $processor->dispatch('set_sim_length', ['SimLengthInDays' => '999']);

        $this->assertFalse($result['success']);
        $this->assertStringContainsString('between', $result['message']);
    }

    public function testSimLengthValid(): void
    {
        $mock = $this->createMock(LeagueControlPanelRepositoryInterface::class);
        $mock->expects($this->once())
            ->method('setSimLengthInDays')
            ->with(7);

        $processor = new LeagueControlPanelProcessor($mock, self::createStub(LeagueControlPanelAwardGenerationServiceInterface::class));
        $result = $processor->dispatch('set_sim_length', ['SimLengthInDays' => '7']);

        $this->assertTrue($result['success']);
        $this->assertStringContainsString('7', $result['message']);
    }

    // --- Allow Trades ---

    public function testAllowTradesInvalidValue(): void
    {
        $processor = $this->createProcessorWithStub();

        $result = $processor->dispatch('set_allow_trades', ['Trades' => 'Maybe']);

        $this->assertFalse($result['success']);
    }

    public function testAllowTradesValidValue(): void
    {
        $mock = $this->createMock(LeagueControlPanelRepositoryInterface::class);
        $mock->expects($this->once())
            ->method('setAllowTrades')
            ->with('Yes');

        $processor = new LeagueControlPanelProcessor($mock, self::createStub(LeagueControlPanelAwardGenerationServiceInterface::class));
        $result = $processor->dispatch('set_allow_trades', ['Trades' => 'Yes']);

        $this->assertTrue($result['success']);
        $this->assertStringContainsString('Yes', $result['message']);
    }

    // --- Allow Waivers ---

    public function testAllowWaiversInvalidValue(): void
    {
        $processor = $this->createProcessorWithStub();

        $result = $processor->dispatch('set_allow_waivers', ['Waivers' => 'Maybe']);

        $this->assertFalse($result['success']);
    }

    public function testAllowWaiversValidValue(): void
    {
        $mock = $this->createMock(LeagueControlPanelRepositoryInterface::class);
        $mock->expects($this->once())
            ->method('setAllowWaivers')
            ->with('No');

        $processor = new LeagueControlPanelProcessor($mock, self::createStub(LeagueControlPanelAwardGenerationServiceInterface::class));
        $result = $processor->dispatch('set_allow_waivers', ['Waivers' => 'No']);

        $this->assertTrue($result['success']);
    }

    // --- Show Draft Link ---

    public function testShowDraftLinkInvalidValue(): void
    {
        $processor = $this->createProcessorWithStub();

        $result = $processor->dispatch('set_show_draft_link', ['ShowDraftLink' => 'Yes']);

        $this->assertFalse($result['success']);
    }

    public function testShowDraftLinkValidValue(): void
    {
        $mock = $this->createMock(LeagueControlPanelRepositoryInterface::class);
        $mock->expects($this->once())
            ->method('setShowDraftLink')
            ->with('On');

        $processor = new LeagueControlPanelProcessor($mock, self::createStub(LeagueControlPanelAwardGenerationServiceInterface::class));
        $result = $processor->dispatch('set_show_draft_link', ['ShowDraftLink' => 'On']);

        $this->assertTrue($result['success']);
        $this->assertStringContainsString('On', $result['message']);
    }

    // --- FA Notifications ---

    public function testFaNotificationsInvalidValue(): void
    {
        $processor = $this->createProcessorWithStub();

        $result = $processor->dispatch('toggle_fa_notifications', ['FANotifs' => 'Yes']);

        $this->assertFalse($result['success']);
    }

    public function testFaNotificationsValidValue(): void
    {
        $mock = $this->createMock(LeagueControlPanelRepositoryInterface::class);
        $mock->expects($this->once())
            ->method('setFreeAgencyNotifications')
            ->with('On');

        $processor = new LeagueControlPanelProcessor($mock, self::createStub(LeagueControlPanelAwardGenerationServiceInterface::class));
        $result = $processor->dispatch('toggle_fa_notifications', ['FANotifs' => 'On']);

        $this->assertTrue($result['success']);
        $this->assertStringContainsString('On', $result['message']);
    }

    // --- Sim Recap Posting ---

    public function testSetSimRecapPostingStoresOn(): void
    {
        $mock = $this->createMock(LeagueControlPanelRepositoryInterface::class);
        $mock->expects($this->once())
            ->method('setSimRecapPosting')
            ->with('On');

        $processor = new LeagueControlPanelProcessor($mock, self::createStub(LeagueControlPanelAwardGenerationServiceInterface::class));
        $result = $processor->dispatch('set_sim_recap_posting', ['SimRecapPosting' => 'On']);

        $this->assertTrue($result['success']);
        $this->assertSame('Sim recap Discord posting set to On.', $result['message']);
    }

    #[DataProvider('invalidSimRecapPostingProvider')]
    public function testSetSimRecapPostingRejectsInvalidValue(mixed $value): void
    {
        $mock = $this->createMock(LeagueControlPanelRepositoryInterface::class);
        $mock->expects($this->never())->method('setSimRecapPosting');

        $processor = new LeagueControlPanelProcessor($mock, self::createStub(LeagueControlPanelAwardGenerationServiceInterface::class));
        $result = $processor->dispatch('set_sim_recap_posting', ['SimRecapPosting' => $value]);

        $this->assertFalse($result['success']);
        $this->assertSame('Invalid sim recap posting value.', $result['message']);
    }

    /**
     * @return list<array{mixed}>
     */
    public static function invalidSimRecapPostingProvider(): array
    {
        return [
            ['Maybe'],
            ['on'],
            [''],
            [null],
        ];
    }

    public function testSetSimRecapPostingNotAvailableInOlympics(): void
    {
        $mock = $this->createMock(LeagueControlPanelRepositoryInterface::class);
        $mock->expects($this->never())->method('setSimRecapPosting');

        $processor = new LeagueControlPanelProcessor(
            $mock,
            self::createStub(LeagueControlPanelAwardGenerationServiceInterface::class),
            LeagueContext::LEAGUE_OLYMPICS
        );
        $result = $processor->dispatch('set_sim_recap_posting', ['SimRecapPosting' => 'On']);

        $this->assertFalse($result['success']);
        $this->assertStringContainsString('not available', $result['message']);
    }

    // --- Trivia ---

    public function testActivateTrivia(): void
    {
        $mock = $this->createMock(LeagueControlPanelRepositoryInterface::class);
        $mock->expects($this->once())
            ->method('activateTriviaMode');

        $processor = new LeagueControlPanelProcessor($mock, self::createStub(LeagueControlPanelAwardGenerationServiceInterface::class));
        $result = $processor->dispatch('activate_trivia', []);

        $this->assertTrue($result['success']);
        $this->assertStringContainsString('turned on', $result['message']);
    }

    public function testDeactivateTrivia(): void
    {
        $mock = $this->createMock(LeagueControlPanelRepositoryInterface::class);
        $mock->expects($this->once())
            ->method('deactivateTriviaMode');

        $processor = new LeagueControlPanelProcessor($mock, self::createStub(LeagueControlPanelAwardGenerationServiceInterface::class));
        $result = $processor->dispatch('deactivate_trivia', []);

        $this->assertTrue($result['success']);
        $this->assertStringContainsString('turned off', $result['message']);
    }

    // --- Delete Draft Placeholders ---

    public function testDeleteDraftPlaceholders(): void
    {
        $mock = $this->createMock(LeagueControlPanelRepositoryInterface::class);
        $mock->expects($this->once())
            ->method('deleteDraftPlaceholders')
            ->willReturn(5);

        $processor = new LeagueControlPanelProcessor($mock, self::createStub(LeagueControlPanelAwardGenerationServiceInterface::class));
        $result = $processor->dispatch('delete_draft_placeholders', []);

        $this->assertTrue($result['success']);
        $this->assertStringContainsString('5 draft placeholder(s)', $result['message']);
    }

    // --- Delete Outdated Buyouts/Cash ---

    public function testDeleteOutdatedBuyoutsAndCash(): void
    {
        $mock = $this->createMock(LeagueControlPanelRepositoryInterface::class);
        $mock->expects($this->once())
            ->method('deleteOutdatedBuyoutsAndCash')
            ->willReturn(3);

        $processor = new LeagueControlPanelProcessor($mock, self::createStub(LeagueControlPanelAwardGenerationServiceInterface::class));
        $result = $processor->dispatch('delete_outdated_buyouts_cash', []);

        $this->assertTrue($result['success']);
        $this->assertSame('Deleted 3 outdated buyout/cash consideration(s) from `ibl_cash_considerations`.', $result['message']);
    }

    public function testDeleteOutdatedBuyoutsAndCashIsCallableDirectly(): void
    {
        $mock = $this->createMock(LeagueControlPanelRepositoryInterface::class);
        $mock->expects($this->once())
            ->method('deleteOutdatedBuyoutsAndCash')
            ->willReturn(0);

        $processor = new LeagueControlPanelProcessor($mock, self::createStub(LeagueControlPanelAwardGenerationServiceInterface::class));

        $this->assertSame(
            ['success' => true, 'message' => 'Deleted 0 outdated buyout/cash consideration(s) from `ibl_cash_considerations`.'],
            $processor->deleteOutdatedBuyoutsAndCash(),
        );
    }

    // --- Reset actions ---

    public function testResetContractExtensions(): void
    {
        $mock = $this->createMock(LeagueControlPanelRepositoryInterface::class);
        $mock->expects($this->once())
            ->method('resetAllContractExtensions');

        $processor = new LeagueControlPanelProcessor($mock, self::createStub(LeagueControlPanelAwardGenerationServiceInterface::class));
        $result = $processor->dispatch('reset_contract_extensions', []);

        $this->assertTrue($result['success']);
        $this->assertStringContainsString('contract extensions', $result['message']);
    }

    public function testResetMlesLles(): void
    {
        $mock = $this->createMock(LeagueControlPanelRepositoryInterface::class);
        $mock->expects($this->once())
            ->method('resetAllMlesAndLles');

        $processor = new LeagueControlPanelProcessor($mock, self::createStub(LeagueControlPanelAwardGenerationServiceInterface::class));
        $result = $processor->dispatch('reset_mles_lles', []);

        $this->assertTrue($result['success']);
        $this->assertStringContainsString('MLEs and LLEs', $result['message']);
    }

    public function testResetAsgVoting(): void
    {
        $mock = $this->createMock(LeagueControlPanelRepositoryInterface::class);
        $mock->expects($this->once())
            ->method('resetAllStarVoting');

        $processor = new LeagueControlPanelProcessor($mock, self::createStub(LeagueControlPanelAwardGenerationServiceInterface::class));
        $result = $processor->dispatch('reset_asg_voting', []);

        $this->assertTrue($result['success']);
        $this->assertStringContainsString('ASG Voting', $result['message']);
    }

    public function testResetEoyVoting(): void
    {
        $mock = $this->createMock(LeagueControlPanelRepositoryInterface::class);
        $mock->expects($this->once())
            ->method('resetEndOfYearVoting');

        $processor = new LeagueControlPanelProcessor($mock, self::createStub(LeagueControlPanelAwardGenerationServiceInterface::class));
        $result = $processor->dispatch('reset_eoy_voting', []);

        $this->assertTrue($result['success']);
        $this->assertStringContainsString('EOY Voting', $result['message']);
    }

    public function testSetWaiversToFreeAgents(): void
    {
        $mock = $this->createMock(LeagueControlPanelRepositoryInterface::class);
        $mock->expects($this->once())
            ->method('setWaiversToFreeAgents');

        $processor = new LeagueControlPanelProcessor($mock, self::createStub(LeagueControlPanelAwardGenerationServiceInterface::class));
        $result = $processor->dispatch('set_waivers_to_free_agents', []);

        $this->assertTrue($result['success']);
        $this->assertStringContainsString('Free Agents', $result['message']);
    }

    // --- PFW ---

    public function testPfwFailsOutsideDraftOrFreeAgency(): void
    {
        $processor = $this->createProcessorWithStub();

        $result = $processor->dispatch('set_fa_factors_pfw', ['current_phase' => 'Regular Season']);

        $this->assertFalse($result['success']);
        $this->assertStringContainsString('Draft or Free Agency', $result['message']);
    }

    public function testPfwSucceedsDuringDraft(): void
    {
        $mock = $this->createMock(LeagueControlPanelRepositoryInterface::class);
        $mock->expects($this->once())
            ->method('setFreeAgencyFactorsForPfw');

        $processor = new LeagueControlPanelProcessor($mock, self::createStub(LeagueControlPanelAwardGenerationServiceInterface::class));
        $result = $processor->dispatch('set_fa_factors_pfw', ['current_phase' => 'Draft']);

        $this->assertTrue($result['success']);
        $this->assertStringContainsString('Play For Winner', $result['message']);
    }

    public function testPfwSucceedsDuringFreeAgency(): void
    {
        $mock = $this->createMock(LeagueControlPanelRepositoryInterface::class);
        $mock->expects($this->once())
            ->method('setFreeAgencyFactorsForPfw');

        $processor = new LeagueControlPanelProcessor($mock, self::createStub(LeagueControlPanelAwardGenerationServiceInterface::class));
        $result = $processor->dispatch('set_fa_factors_pfw', ['current_phase' => 'Free Agency']);

        $this->assertTrue($result['success']);
    }

    // --- Generate Awards ---

    public function testGenerateAwardsFailsOutsidePlayoffsOrDraft(): void
    {
        $stub = self::createStub(LeagueControlPanelRepositoryInterface::class);
        $stub->method('getSetting')->willReturnMap([
            ['Current Season Phase', 'Regular Season'],
        ]);

        $processor = new LeagueControlPanelProcessor($stub, self::createStub(LeagueControlPanelAwardGenerationServiceInterface::class));
        $result = $processor->dispatch('generate_awards', []);

        $this->assertFalse($result['success']);
        $this->assertStringContainsString('Playoffs or Draft', $result['message']);
    }

    public function testGenerateAwardsFailsWhenYearSettingMissing(): void
    {
        $stub = self::createStub(LeagueControlPanelRepositoryInterface::class);
        $stub->method('getSetting')->willReturnMap([
            ['Current Season Phase', 'Playoffs'],
            ['Current Season Ending Year', null],
        ]);

        $processor = new LeagueControlPanelProcessor($stub, self::createStub(LeagueControlPanelAwardGenerationServiceInterface::class));
        $result = $processor->dispatch('generate_awards', []);

        $this->assertFalse($result['success']);
        $this->assertStringContainsString('Season Ending Year', $result['message']);
    }

    private function writeLeadersHtm(): void
    {
        $dir = self::$tempRoot . '/ibl/IBL';
        if (!is_dir($dir)) {
            mkdir($dir, 0777, true);
        }
        file_put_contents($dir . '/Leaders.htm', '<html></html>');
    }

    public function testGenerateAwardsFailsWhenLeadersHtmMissing(): void
    {
        $stub = self::createStub(LeagueControlPanelRepositoryInterface::class);
        $stub->method('getSetting')->willReturnMap([
            ['Current Season Phase', 'Playoffs'],
            ['Current Season Ending Year', '2026'],
        ]);

        $processor = new LeagueControlPanelProcessor($stub, self::createStub(LeagueControlPanelAwardGenerationServiceInterface::class));
        $result = $processor->dispatch('generate_awards', []);

        $this->assertFalse($result['success']);
        $this->assertStringContainsString('Leaders.htm not found', $result['message']);
    }

    public function testGenerateAwardsSuccessDelegatesToService(): void
    {
        $this->writeLeadersHtm();

        $stub = self::createStub(LeagueControlPanelRepositoryInterface::class);
        $stub->method('getSetting')->willReturnMap([
            ['Current Season Phase', 'Playoffs'],
            ['Current Season Ending Year', '2026'],
        ]);

        $expectedPath = self::$tempRoot . '/ibl/IBL/Leaders.htm';
        $awardMock = $this->createMock(LeagueControlPanelAwardGenerationServiceInterface::class);
        $awardMock->expects($this->once())
            ->method('generateSeasonAwards')
            ->with(2026, $expectedPath)
            ->willReturn(['success' => true, 'message' => 'Awards generated: 92 inserted, 0 skipped.', 'inserted' => 92, 'skipped' => 0]);

        $processor = new LeagueControlPanelProcessor($stub, $awardMock);
        $result = $processor->dispatch('generate_awards', []);

        $this->assertTrue($result['success']);
        $this->assertStringContainsString('Awards generated', $result['message']);
    }

    public function testGenerateAwardsSucceedsDuringDraft(): void
    {
        $this->writeLeadersHtm();

        $stub = self::createStub(LeagueControlPanelRepositoryInterface::class);
        $stub->method('getSetting')->willReturnMap([
            ['Current Season Phase', 'Draft'],
            ['Current Season Ending Year', '2026'],
        ]);

        $awardStub = self::createStub(LeagueControlPanelAwardGenerationServiceInterface::class);
        $awardStub->method('generateSeasonAwards')
            ->willReturn(['success' => true, 'message' => 'Awards generated.', 'inserted' => 5, 'skipped' => 0]);

        $processor = new LeagueControlPanelProcessor($stub, $awardStub);
        $result = $processor->dispatch('generate_awards', []);

        $this->assertTrue($result['success']);
    }

    // --- Set Finals MVP ---

    public function testSetFinalsMvpFailsWhenNameEmpty(): void
    {
        $processor = $this->createProcessorWithStub();

        $result = $processor->dispatch('set_finals_mvp', ['finals_mvp_name' => '']);

        $this->assertFalse($result['success']);
        $this->assertStringContainsString('cannot be empty', $result['message']);
    }

    public function testSetFinalsMvpFailsWhenYearSettingMissing(): void
    {
        $stub = self::createStub(LeagueControlPanelRepositoryInterface::class);
        $stub->method('getSetting')->willReturnMap([
            ['Current Season Ending Year', null],
        ]);

        $processor = new LeagueControlPanelProcessor($stub, self::createStub(LeagueControlPanelAwardGenerationServiceInterface::class));
        $result = $processor->dispatch('set_finals_mvp', ['finals_mvp_name' => 'James Harden']);

        $this->assertFalse($result['success']);
        $this->assertStringContainsString('Season Ending Year', $result['message']);
    }

    public function testSetFinalsMvpSuccessCallsUpsertAward(): void
    {
        $mock = $this->createMock(LeagueControlPanelRepositoryInterface::class);
        $mock->method('getSetting')->willReturnMap([
            ['Current Season Ending Year', '2026'],
        ]);
        $mock->expects($this->once())
            ->method('upsertAward')
            ->with(2026, 'IBL Finals MVP', 'James Harden');

        $processor = new LeagueControlPanelProcessor($mock, self::createStub(LeagueControlPanelAwardGenerationServiceInterface::class));
        $result = $processor->dispatch('set_finals_mvp', ['finals_mvp_name' => 'James Harden']);

        $this->assertTrue($result['success']);
        $this->assertStringContainsString('James Harden', $result['message']);
        $this->assertStringContainsString('2026', $result['message']);
    }

    /**
     * @return array<string, array{bool, list<int>, string}> [row has no pid, pids for the name, reason shown]
     */
    public static function finalsMvpNoteProvider(): array
    {
        return [
            'shared name and no pid' => [true, [200000001, 200000002], 'two players share that name'],
            'shared name with a pid' => [false, [200000001, 200000002], ''],
            'one player and no pid' => [true, [200000001], ''],
            'nobody and no pid' => [true, [], 'no player has that name'],
        ];
    }

    /**
     * @param list<int> $pids
     */
    #[\PHPUnit\Framework\Attributes\DataProvider('finalsMvpNoteProvider')]
    public function testSetFinalsMvpSaysWhyARowIsNotLinked(bool $noPid, array $pids, string $reason): void
    {
        $stub = self::createStub(LeagueControlPanelRepositoryInterface::class);
        $stub->method('getSetting')->willReturnMap([['Current Season Ending Year', '2026']]);
        $stub->method('awardHasNoPid')->willReturn($noPid);
        $stub->method('findAwardPids')->willReturn($pids);
        $processor = new LeagueControlPanelProcessor($stub, self::createStub(LeagueControlPanelAwardGenerationServiceInterface::class));

        $result = $processor->dispatch('set_finals_mvp', ['finals_mvp_name' => 'James Harden']);

        $note = $reason === '' ? '' : " IBL Finals MVP for James Harden is not linked to a player because {$reason}.";
        $this->assertSame('IBL Finals MVP set to James Harden for 2026.' . $note, $result['message']);
    }

    // --- Admin Action Logging ---

    public function testDispatchLogsOnSuccessfulAction(): void
    {
        $handler = new TestHandler();
        LoggerFactory::forTesting($handler);

        $mock = $this->createMock(LeagueControlPanelRepositoryInterface::class);
        $mock->expects($this->once())->method('setSeasonPhase')->with('Preseason');

        $processor = new LeagueControlPanelProcessor($mock, self::createStub(LeagueControlPanelAwardGenerationServiceInterface::class));
        $processor->dispatch('set_season_phase', ['SeasonPhase' => 'Preseason']);

        $this->assertTrue($handler->hasInfoThatContains('admin_action'));
    }

    public function testDispatchDoesNotLogOnFailedAction(): void
    {
        $handler = new TestHandler();
        LoggerFactory::forTesting($handler);

        $processor = $this->createProcessorWithStub();
        $processor->dispatch('set_season_phase', ['SeasonPhase' => 'InvalidPhase']);

        $this->assertFalse($handler->hasInfoRecords());
    }

    public function testOlympicsRejectsSetAllowTrades(): void
    {
        $processor = $this->createOlympicsProcessorWithStub();
        $result = $processor->dispatch('set_allow_trades', ['Trades' => 'Yes']);

        $this->assertFalse($result['success']);
        $this->assertStringContainsString('not available', $result['message']);
    }

    public function testOlympicsAllowsSetSimLength(): void
    {
        $mock = $this->createMock(LeagueControlPanelRepositoryInterface::class);
        $mock->expects($this->once())->method('setSimLengthInDays')->with(5);

        $processor = new LeagueControlPanelProcessor(
            $mock,
            self::createStub(LeagueControlPanelAwardGenerationServiceInterface::class),
            LeagueContext::LEAGUE_OLYMPICS,
        );
        $result = $processor->dispatch('set_sim_length', ['SimLengthInDays' => '5']);

        $this->assertTrue($result['success']);
    }

    /**
     * @return list<array{string}>
     */
    public static function iblOnlyActionsProvider(): array
    {
        return [
            ['set_allow_trades'],
            ['set_allow_waivers'],
            ['set_show_draft_link'],
            ['toggle_fa_notifications'],
            ['activate_trivia'],
            ['deactivate_trivia'],
            ['delete_draft_placeholders'],
            ['delete_outdated_buyouts_cash'],
            ['reset_contract_extensions'],
            ['reset_mles_lles'],
            ['reset_asg_voting'],
            ['reset_eoy_voting'],
            ['set_waivers_to_free_agents'],
            ['set_fa_factors_pfw'],
            ['update_tradition'],
            ['generate_awards'],
            ['set_finals_mvp'],
        ];
    }

    #[DataProvider('iblOnlyActionsProvider')]
    public function testOlympicsRejectsIblOnlyAction(string $action): void
    {
        $processor = $this->createOlympicsProcessorWithStub();
        $result = $processor->dispatch($action, []);

        $this->assertFalse($result['success']);
        $this->assertStringContainsString('not available', $result['message']);
    }

    // --- update_tradition ---

    public function testUpdateTraditionUpdatesEachTeamWithRoundedAverages(): void
    {
        $maintenanceMock = $this->createMock(MaintenanceRepositoryInterface::class);
        $maintenanceMock->method('getAllTeams')->willReturn([['team_name' => 'Miami']]);
        $maintenanceMock->method('getTeamSeasonRecords')->willReturn([
            ['year' => 2023, 'wins' => 50, 'losses' => 32],
            ['year' => 2022, 'wins' => 41, 'losses' => 41],
            ['year' => 2021, 'wins' => 45, 'losses' => 37],
        ]);
        // avg wins 45.33 -> 45, avg losses 36.67 -> 37
        $maintenanceMock->expects($this->once())
            ->method('updateTeamTradition')
            ->with('Miami', 45, 37);

        $stub = self::createStub(LeagueControlPanelRepositoryInterface::class);
        $stub->method('getSetting')->willReturn('2024');
        $awardStub = self::createStub(LeagueControlPanelAwardGenerationServiceInterface::class);
        $processor = new LeagueControlPanelProcessor($stub, $awardStub, LeagueContext::LEAGUE_IBL, $maintenanceMock);

        $result = $processor->dispatch('update_tradition', []);

        $this->assertTrue($result['success']);
        $this->assertStringContainsString('1 team', $result['message']);
    }

    public function testUpdateTraditionSkipsTeamWithZeroCompleteSeasons(): void
    {
        $maintenanceMock = $this->createMock(MaintenanceRepositoryInterface::class);
        $maintenanceMock->method('getAllTeams')->willReturn([['team_name' => 'Miami']]);
        $maintenanceMock->method('getTeamSeasonRecords')->willReturn([]);
        $maintenanceMock->expects($this->never())->method('updateTeamTradition');

        $stub = self::createStub(LeagueControlPanelRepositoryInterface::class);
        $stub->method('getSetting')->willReturn('2024');
        $awardStub = self::createStub(LeagueControlPanelAwardGenerationServiceInterface::class);
        $processor = new LeagueControlPanelProcessor($stub, $awardStub, LeagueContext::LEAGUE_IBL, $maintenanceMock);

        $result = $processor->dispatch('update_tradition', []);

        $this->assertTrue($result['success']);
        $this->assertStringContainsString('0 team', $result['message']);
    }

    public function testUpdateTraditionAbortsAndWritesNothingWhenASeasonHasWrongGameCount(): void
    {
        $maintenanceMock = $this->createMock(MaintenanceRepositoryInterface::class);
        $maintenanceMock->method('getAllTeams')->willReturn([['team_name' => 'Miami']]);
        $maintenanceMock->method('getTeamSeasonRecords')->willReturn([
            ['year' => 2023, 'wins' => 82, 'losses' => 37],  // 119 games — phantom-boxscore anomaly
            ['year' => 2022, 'wins' => 50, 'losses' => 32],
        ]);
        $maintenanceMock->expects($this->never())->method('updateTeamTradition');

        $stub = self::createStub(LeagueControlPanelRepositoryInterface::class);
        $stub->method('getSetting')->willReturn('2024');
        $awardStub = self::createStub(LeagueControlPanelAwardGenerationServiceInterface::class);
        $processor = new LeagueControlPanelProcessor($stub, $awardStub, LeagueContext::LEAGUE_IBL, $maintenanceMock);

        $result = $processor->dispatch('update_tradition', []);

        $this->assertFalse($result['success']);
    }

    public function testUpdateTraditionNamesOffendingTeamAndYearInFailureMessage(): void
    {
        $maintenanceMock = self::createStub(MaintenanceRepositoryInterface::class);
        $maintenanceMock->method('getAllTeams')->willReturn([['team_name' => 'Miami']]);
        $maintenanceMock->method('getTeamSeasonRecords')->willReturn([
            ['year' => 2023, 'wins' => 82, 'losses' => 37],  // 119 games
        ]);

        $stub = self::createStub(LeagueControlPanelRepositoryInterface::class);
        $stub->method('getSetting')->willReturn('2024');
        $awardStub = self::createStub(LeagueControlPanelAwardGenerationServiceInterface::class);
        $processor = new LeagueControlPanelProcessor($stub, $awardStub, LeagueContext::LEAGUE_IBL, $maintenanceMock);

        $result = $processor->dispatch('update_tradition', []);

        $this->assertFalse($result['success']);
        $this->assertStringContainsString('Miami', $result['message']);
        $this->assertStringContainsString('2023', $result['message']);
    }

    public function testUpdateTraditionSucceedsAndNamesSkippedTeamsWithNoHistory(): void
    {
        $maintenanceMock = self::createStub(MaintenanceRepositoryInterface::class);
        $maintenanceMock->method('getAllTeams')->willReturn([
            ['team_name' => 'Miami'],
            ['team_name' => 'Boston'],
        ]);
        $maintenanceMock->method('getTeamSeasonRecords')->willReturnMap([
            ['Miami', 2024, 5, []],
            ['Boston', 2024, 5, [['year' => 2023, 'wins' => 50, 'losses' => 32]]],
        ]);

        $stub = self::createStub(LeagueControlPanelRepositoryInterface::class);
        $stub->method('getSetting')->willReturn('2024');
        $awardStub = self::createStub(LeagueControlPanelAwardGenerationServiceInterface::class);
        $processor = new LeagueControlPanelProcessor($stub, $awardStub, LeagueContext::LEAGUE_IBL, $maintenanceMock);

        $result = $processor->dispatch('update_tradition', []);

        $this->assertTrue($result['success']);
        $this->assertStringContainsString('Miami', $result['message']);
    }

    public function testUpdateTraditionWithoutMaintenanceRepositoryReturnsFailure(): void
    {
        $processor = $this->createProcessorWithStub();

        $result = $processor->dispatch('update_tradition', []);

        $this->assertFalse($result['success']);
        $this->assertStringContainsString('maintenance repository not configured', $result['message']);
    }

    public function testUpdateTraditionExcludesInProgressCurrentSeasonBeforeAveraging(): void
    {
        $maintenanceMock = $this->createMock(MaintenanceRepositoryInterface::class);
        $maintenanceMock->method('getAllTeams')->willReturn([['team_name' => 'Miami']]);
        $maintenanceMock->method('getTeamSeasonRecords')->willReturn([
            ['year' => 2024, 'wins' => 30, 'losses' => 10],  // in-progress (40 games < 82), dropped by array_shift
            ['year' => 2023, 'wins' => 50, 'losses' => 32],
            ['year' => 2022, 'wins' => 40, 'losses' => 42],
        ]);
        // in-progress 2024 row excluded; avg of 2023+2022: wins=(50+40)/2=45, losses=(32+42)/2=37
        $maintenanceMock->expects($this->once())
            ->method('updateTeamTradition')
            ->with('Miami', 45, 37);

        $stub = self::createStub(LeagueControlPanelRepositoryInterface::class);
        $stub->method('getSetting')->willReturn('2024');
        $awardStub = self::createStub(LeagueControlPanelAwardGenerationServiceInterface::class);
        $processor = new LeagueControlPanelProcessor($stub, $awardStub, LeagueContext::LEAGUE_IBL, $maintenanceMock);

        $result = $processor->dispatch('update_tradition', []);

        $this->assertTrue($result['success']);
    }

    public function testUpdateTraditionAveragesOnlyFirstFiveSeasonsWhenMoreRowsReturned(): void
    {
        $maintenanceMock = self::createMock(MaintenanceRepositoryInterface::class);
        $maintenanceMock->method('getAllTeams')->willReturn([['team_name' => 'Miami']]);
        $maintenanceMock->method('getTeamSeasonRecords')->willReturn([
            ['year' => 2023, 'wins' => 46, 'losses' => 36],
            ['year' => 2022, 'wins' => 46, 'losses' => 36],
            ['year' => 2021, 'wins' => 46, 'losses' => 36],
            ['year' => 2020, 'wins' => 46, 'losses' => 36],
            ['year' => 2019, 'wins' => 56, 'losses' => 26],
            ['year' => 2018, 'wins' => 10, 'losses' => 72],
            ['year' => 2017, 'wins' => 10, 'losses' => 72],
        ]);
        $maintenanceMock->expects($this->once())
            ->method('updateTeamTradition')
            ->with('Miami', 48, 34);
        $processor = $this->createTraditionProcessor($maintenanceMock);

        $result = $processor->dispatch('update_tradition', []);

        $this->assertTrue($result['success']);
    }

    public function testUpdateTraditionDropsCurrentYearNewestRowWithEightyOneGames(): void
    {
        $maintenanceMock = self::createMock(MaintenanceRepositoryInterface::class);
        $maintenanceMock->method('getAllTeams')->willReturn([['team_name' => 'Miami']]);
        $maintenanceMock->method('getTeamSeasonRecords')->willReturn([
            ['year' => 2024, 'wins' => 41, 'losses' => 40],
            ['year' => 2023, 'wins' => 50, 'losses' => 32],
        ]);
        $maintenanceMock->expects($this->once())
            ->method('updateTeamTradition')
            ->with('Miami', 50, 32);
        $processor = $this->createTraditionProcessor($maintenanceMock);

        $result = $processor->dispatch('update_tradition', []);

        $this->assertSame(['success' => true, 'message' => 'Free agency tradition factors updated for 1 team(s).'], $result);
    }

    public function testUpdateTraditionKeepsCurrentYearNewestRowWithEightyTwoGames(): void
    {
        $maintenanceMock = self::createMock(MaintenanceRepositoryInterface::class);
        $maintenanceMock->method('getAllTeams')->willReturn([['team_name' => 'Miami']]);
        $maintenanceMock->method('getTeamSeasonRecords')->willReturn([
            ['year' => 2024, 'wins' => 60, 'losses' => 22],
            ['year' => 2023, 'wins' => 40, 'losses' => 42],
        ]);
        $maintenanceMock->expects($this->once())
            ->method('updateTeamTradition')
            ->with('Miami', 50, 32);
        $processor = $this->createTraditionProcessor($maintenanceMock);

        $result = $processor->dispatch('update_tradition', []);

        $this->assertTrue($result['success']);
    }

    public function testUpdateTraditionReportsShortNewestRowFromPriorYearAsAnomaly(): void
    {
        $maintenanceMock = self::createMock(MaintenanceRepositoryInterface::class);
        $maintenanceMock->method('getAllTeams')->willReturn([['team_name' => 'Miami']]);
        $maintenanceMock->method('getTeamSeasonRecords')->willReturn([
            ['year' => 2023, 'wins' => 41, 'losses' => 40],
            ['year' => 2022, 'wins' => 50, 'losses' => 32],
        ]);
        $maintenanceMock->expects($this->never())->method('updateTeamTradition');
        $processor = $this->createTraditionProcessor($maintenanceMock);

        $result = $processor->dispatch('update_tradition', []);

        $this->assertSame([
            'success' => false,
            'message' => 'Tradition update aborted — unexpected game counts in 1 season(s): Miami 2023: 81 games. No tradition factors were changed; fix the boxscore data and re-run.',
        ], $result);
    }

    public function testUpdateTraditionRoundsHalfAveragesUp(): void
    {
        $maintenanceMock = self::createMock(MaintenanceRepositoryInterface::class);
        $maintenanceMock->method('getAllTeams')->willReturn([['team_name' => 'Miami']]);
        $maintenanceMock->method('getTeamSeasonRecords')->willReturn([
            ['year' => 2023, 'wins' => 41, 'losses' => 41],
            ['year' => 2022, 'wins' => 42, 'losses' => 40],
        ]);
        $maintenanceMock->expects($this->once())
            ->method('updateTeamTradition')
            ->with('Miami', 42, 41);
        $processor = $this->createTraditionProcessor($maintenanceMock);

        $result = $processor->dispatch('update_tradition', []);

        $this->assertTrue($result['success']);
    }

    public function testUpdateTraditionAbortsWhenSeasonEndingYearSettingMissing(): void
    {
        $maintenanceMock = self::createMock(MaintenanceRepositoryInterface::class);
        $maintenanceMock->expects($this->never())->method('getAllTeams');
        $processor = $this->createTraditionProcessor($maintenanceMock, null);

        $result = $processor->dispatch('update_tradition', []);

        $this->assertSame(
            ['success' => false, 'message' => 'Tradition update aborted: Current Season Ending Year setting not found.'],
            $result,
        );
    }

    public function testUpdateTraditionJoinsMultipleAnomaliesWithSemicolonsAndWritesNothing(): void
    {
        $maintenanceMock = self::createMock(MaintenanceRepositoryInterface::class);
        $maintenanceMock->method('getAllTeams')->willReturn([
            ['team_name' => 'Miami'],
            ['team_name' => 'Boston'],
            ['team_name' => 'Chicago'],
        ]);
        $maintenanceMock->method('getTeamSeasonRecords')->willReturnMap([
            ['Miami', 2024, 5, [
                ['year' => 2023, 'wins' => 82, 'losses' => 37],
                ['year' => 2022, 'wins' => 40, 'losses' => 40],
            ]],
            ['Boston', 2024, 5, [['year' => 2023, 'wins' => 50, 'losses' => 32]]],
            ['Chicago', 2024, 5, [['year' => 2023, 'wins' => 41, 'losses' => 40]]],
        ]);
        $maintenanceMock->expects($this->never())->method('updateTeamTradition');
        $processor = $this->createTraditionProcessor($maintenanceMock);

        $result = $processor->dispatch('update_tradition', []);

        $this->assertSame([
            'success' => false,
            'message' => 'Tradition update aborted — unexpected game counts in 3 season(s): Miami 2023: 119 games; Miami 2022: 80 games; Chicago 2023: 81 games. No tradition factors were changed; fix the boxscore data and re-run.',
        ], $result);
    }

    public function testUpdateTraditionListsAllSkippedTeamsCommaSeparatedInSuccessMessage(): void
    {
        $maintenanceStub = self::createStub(MaintenanceRepositoryInterface::class);
        $maintenanceStub->method('getAllTeams')->willReturn([
            ['team_name' => 'Miami'],
            ['team_name' => 'Boston'],
            ['team_name' => 'Chicago'],
            ['team_name' => 'Denver'],
        ]);
        $maintenanceStub->method('getTeamSeasonRecords')->willReturnMap([
            ['Miami', 2024, 5, []],
            ['Boston', 2024, 5, [['year' => 2023, 'wins' => 50, 'losses' => 32]]],
            ['Chicago', 2024, 5, []],
            ['Denver', 2024, 5, [['year' => 2023, 'wins' => 40, 'losses' => 42]]],
        ]);
        $processor = $this->createTraditionProcessor($maintenanceStub);

        $result = $processor->dispatch('update_tradition', []);

        $this->assertSame([
            'success' => true,
            'message' => 'Free agency tradition factors updated for 2 team(s). Skipped (no completed seasons): Miami, Chicago',
        ], $result);
    }

    // --- simRecapPollerNotice ---

    public function testSimRecapPollerNoticeReturnsNullForPlayoffs(): void
    {
        $processor = $this->createProcessorWithStub();

        $this->assertNull($processor->simRecapPollerNotice('Playoffs'));
    }

    public function testSimRecapPollerNoticeReturnsNullForPreseason(): void
    {
        $processor = $this->createProcessorWithStub();

        $this->assertNull($processor->simRecapPollerNotice('Preseason'));
    }

    public function testSimRecapPollerNoticeReturnsNullForEmptyPhase(): void
    {
        $processor = $this->createProcessorWithStub();

        $this->assertNull($processor->simRecapPollerNotice(''));
    }

    public function testSimRecapPollerNoticeReturnsStringForRegularSeason(): void
    {
        $processor = $this->createProcessorWithStub();

        $notice = $processor->simRecapPollerNotice('Regular Season');

        $this->assertNotNull($notice);
        $this->assertIsString($notice);
    }

    public function testSimRecapPollerNoticeContainsPhaseNameAndKeywords(): void
    {
        $processor = $this->createProcessorWithStub();

        $notice = $processor->simRecapPollerNotice('Regular Season');

        $this->assertIsString($notice);
        $this->assertStringContainsString('Regular Season', $notice);
        $this->assertStringContainsString('sim recaps are enabled', $notice);
        $this->assertStringContainsString('no action needed', $notice);
        $this->assertStringNotContainsString('sim-recap-cron-setup', $notice);
    }

    private function createProcessorWithStub(): LeagueControlPanelProcessor
    {
        $stub = self::createStub(LeagueControlPanelRepositoryInterface::class);
        $awardStub = self::createStub(LeagueControlPanelAwardGenerationServiceInterface::class);
        return new LeagueControlPanelProcessor($stub, $awardStub);
    }

    private function createTraditionProcessor(
        MaintenanceRepositoryInterface $maintenanceRepository,
        ?string $seasonEndingYear = '2024',
    ): LeagueControlPanelProcessor {
        $stub = self::createStub(LeagueControlPanelRepositoryInterface::class);
        $stub->method('getSetting')->willReturn($seasonEndingYear);
        $awardStub = self::createStub(LeagueControlPanelAwardGenerationServiceInterface::class);

        return new LeagueControlPanelProcessor($stub, $awardStub, LeagueContext::LEAGUE_IBL, $maintenanceRepository);
    }

    private function createOlympicsProcessorWithStub(): LeagueControlPanelProcessor
    {
        $stub = self::createStub(LeagueControlPanelRepositoryInterface::class);
        $awardStub = self::createStub(LeagueControlPanelAwardGenerationServiceInterface::class);
        return new LeagueControlPanelProcessor($stub, $awardStub, LeagueContext::LEAGUE_OLYMPICS);
    }
}

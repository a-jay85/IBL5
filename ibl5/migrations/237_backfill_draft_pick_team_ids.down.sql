-- restores: ibl_draft_picks
UPDATE ibl_draft_picks dp
  JOIN ibl_draft_picks_backup_237 b ON b.pickid = dp.pickid
   SET dp.teampick_teamid = b.teampick_teamid,
       dp.owner_teamid = b.owner_teamid
 WHERE dp.pickid = b.pickid;

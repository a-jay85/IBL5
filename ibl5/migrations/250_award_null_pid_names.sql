-- destructive-migration[rewrite-no-backup,down-file-missing]: fixes 17 known award rows whose old values are all written out below; scripts/undo/ holds the manual undo. No down file, because an automatic revert could put a typo back on a row this file never touched.
-- backlog#2755: 17 ibl_awards rows hold a misspelled or swapped name, so the pid backfill found no player.
-- A row is matched by year, award and bad name. It changes only while its pid is NULL and ibl_plr still
-- holds the expected player at that pid, so any other database is left alone. A re-run changes nothing.
CREATE OR REPLACE TEMPORARY TABLE tmp_award_pid_fix (
  year INT NOT NULL,
  bad_award VARCHAR(128) NOT NULL,
  bad_name VARCHAR(32) NOT NULL,
  award VARCHAR(128) NOT NULL,
  pid INT NOT NULL,
  player_name VARCHAR(32) NOT NULL,
  PRIMARY KEY (year, bad_award, bad_name)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

INSERT INTO tmp_award_pid_fix (year, bad_award, bad_name, award, pid, player_name) VALUES
  (1992, 'All-League Third Team', 'Mke Ngo', 'All-League Third Team', 623, 'Mike Ngo'),
  (1992, 'All-Rookie Team (3rd)', 'Malcom Brogdon', 'All-Rookie Team (3rd)', 1245, 'Malcolm Brogdon'),
  (1992, 'Zeljko Rebraca', 'IBL Champion', 'IBL Champion', 655, 'Zeljko Rebraca'),
  (1994, 'Slam Dunk Competition', 'DJ Mbenga', 'Slam Dunk Competition', 643, 'D.J. Mbenga'),
  (1995, 'Rookie-Sophomore Challenge', 'Earl Eatson', 'Rookie-Sophomore Challenge', 1760, 'Earl Watson'),
  (1996, 'Rookie-Sophomore Challenge', 'Juan San Antonio Epifanio', 'Rookie-Sophomore Challenge', 1998, 'Juan Antonio San Epifanio'),
  (1997, 'Rookie of the Year (5th)', 'Peter Skansi', 'Rookie of the Year (5th)', 2723, 'Petar Skansi'),
  (1998, 'Three-Point Contest', 'Troy Muprhy', 'Three-Point Contest', 1759, 'Troy Murphy'),
  (1999, 'Three-Point Contest', 'Troy Muprhy', 'Three-Point Contest', 1759, 'Troy Murphy'),
  (2000, 'Slam Dunk Competition', 'Britney Griner', 'Slam Dunk Competition', 3553, 'Brittney Griner'),
  (2003, 'Olympic Gold Medalist (Serbia)', 'Mikola Milutinov', 'Olympic Gold Medalist (Serbia)', 4503, 'Nikola Milutinov'),
  (2003, 'Slam Dunk Competition', 'David Diep', 'Slam Dunk Competition', 4506, 'Dave Diep'),
  (2006, '6th Man Award (3rd)', 'Sarunas Marciulonis', '6th Man Award (3rd)', 4838, 'Sarunas Marciulionis'),
  (2006, '6th Man Award (5th)', 'Lou Dort', '6th Man Award (5th)', 2997, 'Lu Dort'),
  (2007, 'All-League Second Team', 'Dev in Booker', 'All-League Second Team', 4494, 'Devin Booker'),
  (2007, 'Three-Point Contest', 'Immanuuel Quickley', 'Three-Point Contest', 4852, 'Immanuel Quickley'),
  (2008, 'IBL Champion', 'Gisuppe Giergia', 'IBL Champion', 4159, 'Gisueppe Giergia');

-- Step 1: delete a bad row when the player already holds that award for that year.
DELETE a FROM ibl_awards a
  JOIN tmp_award_pid_fix f ON f.year = a.year AND f.bad_award = a.award AND f.bad_name = a.name
  JOIN ibl_plr p ON p.pid = f.pid AND p.name = f.player_name
  JOIN ibl_awards t ON t.year = f.year AND t.award = f.award AND t.pid = f.pid AND t.table_id <> a.table_id
 WHERE a.pid IS NULL;

-- Step 2: repair every remaining bad row in place. The name comes from ibl_plr, accents included.
UPDATE ibl_awards a
  JOIN tmp_award_pid_fix f ON f.year = a.year AND f.bad_award = a.award AND f.bad_name = a.name
  JOIN ibl_plr p ON p.pid = f.pid AND p.name = f.player_name
   SET a.award = f.award, a.name = p.name, a.pid = p.pid
 WHERE a.pid IS NULL;

-- Manual undo for the migration of the same name. Never runs automatically (scripts/undo/ is outside
-- migrations/). Read the rows first: it assumes the migration changed all 17.
UPDATE ibl_awards SET name = 'Mke Ngo', pid = NULL WHERE year = 1992 AND award = 'All-League Third Team' AND pid = 623;
UPDATE ibl_awards SET name = 'Malcom Brogdon', pid = NULL WHERE year = 1992 AND award = 'All-Rookie Team (3rd)' AND pid = 1245;
UPDATE ibl_awards SET name = 'Earl Eatson', pid = NULL WHERE year = 1995 AND award = 'Rookie-Sophomore Challenge' AND pid = 1760;
UPDATE ibl_awards SET name = 'Juan San Antonio Epifanio', pid = NULL WHERE year = 1996 AND award = 'Rookie-Sophomore Challenge' AND pid = 1998;
UPDATE ibl_awards SET name = 'Peter Skansi', pid = NULL WHERE year = 1997 AND award = 'Rookie of the Year (5th)' AND pid = 2723;
UPDATE ibl_awards SET name = 'Troy Muprhy', pid = NULL WHERE year = 1998 AND award = 'Three-Point Contest' AND pid = 1759;
UPDATE ibl_awards SET name = 'Troy Muprhy', pid = NULL WHERE year = 1999 AND award = 'Three-Point Contest' AND pid = 1759;
UPDATE ibl_awards SET name = 'Britney Griner', pid = NULL WHERE year = 2000 AND award = 'Slam Dunk Competition' AND pid = 3553;
UPDATE ibl_awards SET name = 'Mikola Milutinov', pid = NULL WHERE year = 2003 AND award = 'Olympic Gold Medalist (Serbia)' AND pid = 4503;
UPDATE ibl_awards SET name = 'David Diep', pid = NULL WHERE year = 2003 AND award = 'Slam Dunk Competition' AND pid = 4506;
UPDATE ibl_awards SET name = 'Sarunas Marciulonis', pid = NULL WHERE year = 2006 AND award = '6th Man Award (3rd)' AND pid = 4838;
UPDATE ibl_awards SET name = 'Lou Dort', pid = NULL WHERE year = 2006 AND award = '6th Man Award (5th)' AND pid = 2997;
UPDATE ibl_awards SET name = 'Dev in Booker', pid = NULL WHERE year = 2007 AND award = 'All-League Second Team' AND pid = 4494;
UPDATE ibl_awards SET name = 'Immanuuel Quickley', pid = NULL WHERE year = 2007 AND award = 'Three-Point Contest' AND pid = 4852;
UPDATE ibl_awards SET name = 'Gisuppe Giergia', pid = NULL WHERE year = 2008 AND award = 'IBL Champion' AND pid = 4159;
INSERT INTO ibl_awards (year, award, name) VALUES (1992, 'Zeljko Rebraca', 'IBL Champion');
INSERT INTO ibl_awards (year, award, name) VALUES (1994, 'Slam Dunk Competition', 'DJ Mbenga');

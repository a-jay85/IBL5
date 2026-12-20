/**
 * Builds a JSB player file (IBL5.plr) that holds one made-up player.
 *
 * A .plr line is fixed width. Each entry below is [offset, text]; every other
 * byte is '0'. The offsets match buildFullPlrData() in
 * tests/PlrParser/PlrParserServiceTest.php.
 */
export function buildPlrFile(pid: number, name: string): string {
  const fields: ReadonlyArray<readonly [number, string]> = [
    [0, '   1'], // ordinal
    [4, name.padEnd(32)],
    [36, '25'], // age
    [38, String(pid).padStart(6, '0')],
    [44, ' 1'], // team id
    [46, '  28'], // peak age
    [50, 'PG'],
    [56, '1000'], // real-life minutes
    [108, ' 100'], // real-life fouls
    [286, ' 5'], // years of experience
    [290, ' 2'], // current contract year
    [292, ' 4'], // contract length
    [298, ' 500'], // year 1 salary
    [302, ' 550'], // year 2 salary
    [550, '75'], // height in inches
    [552, '195'], // weight
  ];
  const line = '0'.repeat(700).split('');
  for (const [offset, text] of fields) {
    line.splice(offset, text.length, ...text);
  }
  return `${line.join('')}\r\n`;
}

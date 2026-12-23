**free
// EMPBRWS.RPGLE -- browses STAFF in a subfile, six rows a page. Roll Up and
// Roll Down scroll what Silverlake has already loaded, the same as a real
// 5250 would: no round trip back into the program to turn a page. F3 pops
// a small window asking to confirm before the program actually ends.

dcl-f staff keyed;
dcl-f empbrwsd workstn;

dcl-s ans char(1);

write sflctl;
setll *loval staff;
read staff;
dow not %eof(staff);
  write sflrec;
  read staff;
enddo;

dow *in03 = *off;
  exfmt sflctl;
enddo;

ans = ' ';
dow ans <> 'Y';
  exfmt confirm;
  if ans = 'N';
    *in03 = *off;
    dow *in03 = *off;
      exfmt sflctl;
    enddo;
    ans = ' ';
  endif;
enddo;

*inlr = *on;
return;

<?php
// Copy to github-dispatch.config.php on the production box. Never commit the copy.
// token: fine-grained PAT, single repo a-jay85/IBL5. The client calls workflow_dispatch
//        first, which needs permission Actions: read and write. Without it the client falls
//        back to repository_dispatch, which needs only Contents: read and write. Actions is
//        optional and only enables the run link and the stored run id. Empty token = dispatch
//        disabled; the 10-minute schedule in .github/workflows/sim-recap.yml still drains the queue.
return [
    'token'      => '',
    'repo'       => 'a-jay85/IBL5',
    'event_type' => 'sim-recap',
];

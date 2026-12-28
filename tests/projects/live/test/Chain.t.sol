// SPDX-License-Identifier: MIT
pragma solidity ^0.8.20;

import { Chain } from "../src/Chain.sol";

contract ChainTest {
    /// Holds on the test chain and nowhere else.
    function test_id() public {
        require(new Chain().id() == 31337, "other chain");
    }
}

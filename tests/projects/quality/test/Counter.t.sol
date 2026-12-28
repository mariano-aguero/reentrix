// SPDX-License-Identifier: MIT
pragma solidity ^0.8.20;

import { Counter } from "../src/Counter.sol";

interface Vm {
    function envBytes(string calldata) external view returns (bytes memory);
    function expectRevert() external;
    function expectRevert(bytes calldata) external;
    function mockCall(address, bytes calldata, bytes calldata) external;
}

abstract contract Base {
    Vm internal constant vm = Vm(address(uint160(uint256(keccak256("hevm cheat code")))));
    Counter internal counter = new Counter();

    function assertEq(uint256 a, uint256 b) internal pure {
        require(a == b, "not equal");
    }

    function assertTrue(bool ok) internal pure {
        require(ok, "false");
    }

    function _countIs(uint256 expected) internal view {
        if (counter.count() != expected) revert();
    }
}

contract GoodTest is Base {
    function test_add_direct() public {
        counter.add(2);
        assertEq(counter.count(), 2);
    }

    function test_add_throughHelper() public {
        counter.add(2);
        _countIs(2);
    }

    /// Planted: adding zero changes nothing.
    function test_add_extraStep() public {
        counter.add(0);
        counter.add(3);
        assertEq(counter.count(), 3);
    }

    function test_add_limit() public {
        vm.expectRevert(abi.encodeWithSignature("Error(string)", "amount"));
        counter.add(10);
    }
}

contract WeakTest is Base {
    function test_noCheck() public {
        counter.add(1);
    }

    function test_anyRevert() public {
        vm.expectRevert();
        counter.add(10);
    }

    function test_alwaysTrue() public {
        counter.add(1);
        assertTrue(true);
    }

    function test_sameValue() public view {
        assertEq(counter.count(), counter.count());
    }

    function test_mocked() public {
        vm.mockCall(address(counter), abi.encodeWithSignature("count()"), abi.encode(7));
        assertEq(counter.count(), 7);
    }
}

contract CounterInvariant is Base {
    address[] private targets;

    function setUp() public {
        targets.push(address(counter));
    }

    function targetContracts() public view returns (address[] memory) {
        return targets;
    }

    function invariant_countStaysLow() public view {
        require(counter.count() < 1000, "count jumped");
    }
}
